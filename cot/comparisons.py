"""Calendar-day comparisons of weekly reports, without interpolating observations."""
from datetime import timedelta
from django.db.models import Q
from django.utils import timezone
from .analytics import is_major_oi_change, cot_change
from .models import COTReport


def compare_cftc(*, market='', as_of=None, reports=None):
    cutoff = min(as_of or timezone.localdate(), timezone.localdate())
    reports = (reports if reports is not None else COTReport.objects.filter(source__is_enabled=True)).filter(report_date__lte=cutoff).filter(
        Q(publication_date__isnull=True) | Q(publication_date__lte=cutoff)
    ).select_related('source').prefetch_related('positions').order_by('report_date', 'pk')
    if market:
        reports = reports.filter(market_code=market)
    series = {}
    for report in reports:
        series.setdefault((report.source_id, report.report_type, report.market_code), []).append(report)
    output = []
    for history in series.values():
        current = history[-1]
        current_positions = {p.trader_group: p for p in current.positions.all()}
        for days, label in ((7, '1 tuần'), (20, '20 ngày'), (40, '40 ngày')):
            target = current.report_date - timedelta(days=days)
            previous = next((r for r in reversed(history) if r.report_date <= target), None)
            lag = (target - previous.report_date).days if previous else None
            usable = previous is not None and lag <= 7
            old_positions = {p.trader_group: p for p in previous.positions.all()} if usable else {}
            metrics = [('Open Interest', current.open_interest, previous.open_interest if usable else None)]
            for group in sorted(current_positions.keys() | old_positions.keys()):
                now, old = current_positions.get(group), old_positions.get(group)
                for field, title in (('long_position', 'Long'), ('short_position', 'Short'), ('net_position', 'Net')):
                    metrics.append((f'{group} — {title}', getattr(now, field, None), getattr(old, field, None)))
            for metric, now, old in metrics:
                delta = now - old if now is not None and old is not None else None
                # Signed net positions do not have an unambiguous percentage-change interpretation.
                percent = delta / old * 100 if delta is not None and old and metric == 'Open Interest' else None
                change = cot_change(now, old, net=metric.endswith('Net'),
                                    previous_oi=previous.open_interest if usable else None)
                output.append(dict(market=current.market_name, market_code=current.market_code,
                    source=current.source.name, report_type=current.report_type, current_date=current.report_date,
                    current_publication=current.publication_date, current_id=current.pk,
                    horizon=label, target_date=target, previous_date=previous.report_date if previous else None,
                    previous_publication=previous.publication_date if previous else None,
                    previous_id=previous.pk if previous else None, lag_days=lag, metric=metric,
                    current=now, previous=old, delta=delta, percent=percent,
                    major_oi_change=is_major_oi_change(percent),
                    major_cot_change=metric != 'Open Interest' and change['major'],
                    cot_relative=change['relative'] if metric != 'Open Interest' else None,
                    status='matched' if usable else ('stale' if previous else 'missing')))
    return output
