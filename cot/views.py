from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_POST
from django.contrib.admin.views.decorators import staff_member_required
from django.db.models import Q
from datetime import date
import pandas as pd

from django.utils import timezone

from .analytics import analytics_snapshot, chart_history, is_major_oi_change, oi_ranking, position_dataframe, position_ranking, report_dataframe
from .ai_analyst import generate_ai_report
from .models import AIAnalysisReport, COTReport, SyncRun
from .comparisons import compare_cftc
from .intermarket import snapshot as intermarket_snapshot, rolling_correlation
from .yield_curve import curve_snapshot


def _source_filters(request, reports):
    source = request.GET.get('source', '').strip()
    report_type = request.GET.get('report_type', '').strip()
    if source:
        reports = reports.filter(source_id=int(source)) if source.isdecimal() and len(source) < 10 else reports.none()
    if report_type:
        reports = reports.filter(report_type=report_type) if report_type in COTReport.ReportType.values else reports.none()
    return reports


def _filter_context(request):
    from .models import DataSource
    return {'sources': DataSource.objects.filter(is_enabled=True).order_by('name'),
            'selected_source': request.GET.get('source', '').strip(),
            'report_types': COTReport.ReportType.choices,
            'selected_report_type': request.GET.get('report_type', '').strip()}


def data_health(request):
    from ingestion.health import all_source_health
    return render(request, "ingestion/data_health.html", {"health": all_source_health()})


@staff_member_required
@require_POST
def run_cftc_collector(request):
    from ingestion.connectors import CFTCConnector
    from ingestion.service import CollectionInProgress, collect
    dataset = request.POST.get('dataset', 'legacy')
    try:
        connector = CFTCConnector(dataset)
        since_text = request.POST.get('since', '').strip()
        since = date.fromisoformat(since_text) if since_text else None
        market = request.POST.get('market', '').strip() or None
        if since and since > timezone.localdate():
            raise ValueError('Future date')
        job = collect(dataset, limit=500, since=since, market=market, connector=connector)
    except CollectionInProgress:
        return JsonResponse({'ok': False, 'error': 'A collection job is already running'}, status=409)
    except ValueError:
        return JsonResponse({'ok': False, 'error': 'Bộ dữ liệu hoặc cấu hình nguồn không hợp lệ'}, status=400)
    except Exception as exc:
        return JsonResponse({'ok': False, 'error': type(exc).__name__}, status=502)
    return JsonResponse({'ok': True, 'job_id': job.pk, 'status': job.status})


def dashboard(request):
    market = request.GET.get("market", "").strip()
    asset_group = request.GET.get("asset_group", "").strip()
    reports = COTReport.objects.filter(report_date__lte=timezone.localdate(), source__is_enabled=True).filter(Q(publication_date__isnull=True) | Q(publication_date__lte=timezone.localdate())).order_by("-report_date")
    if market:
        reports = reports.filter(market_code=market)
    if asset_group:
        reports = reports.filter(asset_group=asset_group)
    reports = _source_filters(request, reports)
    report_frame = report_dataframe(reports)
    position_frame = position_dataframe(reports)
    records = report_frame.sort_values("report_date", ascending=False).head(100).where(lambda x: x.notna(), None).to_dict("records") if not report_frame.empty else []
    for record in records:
        record["report_date"] = record["report_date"].date().isoformat()
        if pd.isna(record["oi_change_pct"]):
            record["oi_change_pct"] = None
        record["major_oi_change"] = is_major_oi_change(record["oi_change_pct"])
    history = chart_history(report_frame)
    position_records = position_frame.sort_values("report_date", ascending=False).head(100).astype(object).where(lambda x: x.notna(), None).to_dict("records") if not position_frame.empty else []
    for record in position_records:
        record["report_date"] = str(record["report_date"])
    latest_sync = SyncRun.objects.select_related("source").order_by("-started_at").first()
    context = {"records": records, "position_records": position_records, "history_json": history, "markets": COTReport.objects.values("market_code", "market_name").distinct().order_by("market_name"), "asset_groups": COTReport.objects.exclude(asset_group="").values_list("asset_group", flat=True).distinct().order_by("asset_group"), "selected_market": market, "selected_asset_group": asset_group, "top_increases": oi_ranking(reports, frame=report_frame), "top_decreases": oi_ranking(reports, ascending=True, frame=report_frame), "has_positions": not position_frame.empty, "last_updated": reports.order_by("-synced_at").values_list("synced_at", flat=True).first(), "latest_sync": latest_sync}
    context.update(_filter_context(request))
    latest = report_frame.groupby(['source_id', 'report_type', 'market_code']).tail(1) if not report_frame.empty else report_frame
    context['stats'] = {'reports': len(report_frame), 'series': len(latest),
                        'anomalies': int(latest['oi_anomaly'].sum()) if not latest.empty else 0,
                        'latest_date': reports.order_by('-report_date').values_list('report_date', flat=True).first()}
    latest_date = context['stats']['latest_date']
    context['observation_age_days'] = (timezone.localdate() - latest_date).days if latest_date else None
    return render(request, "cot/dashboard.html", context)


def analytics_dashboard(request):
    if request.method == "POST":
        return generate_ai_analysis(request)
    market = request.GET.get("market", "").strip()
    as_of_text = request.GET.get("as_of", "").strip()
    try:
        as_of = date.fromisoformat(as_of_text) if as_of_text else timezone.localdate()
    except ValueError:
        as_of = timezone.localdate()
        as_of_text = ""
    as_of = min(as_of, timezone.localdate())
    reports = COTReport.objects.filter(report_date__lte=as_of, source__is_enabled=True).filter(Q(publication_date__isnull=True) | Q(publication_date__lte=as_of)).order_by("-report_date") if as_of else COTReport.objects.none()
    if market:
        reports = reports.filter(market_code=market)
    reports = _source_filters(request, reports)
    report_frame = report_dataframe(reports)
    position_frame = position_dataframe(reports)
    history = chart_history(report_frame)
    positions = position_frame.sort_values("report_date", ascending=False).head(200).astype(object).where(lambda x: x.notna(), None).to_dict("records") if not position_frame.empty else []
    for row in positions:
        row["report_date"] = str(row["report_date"])
    latest_ai = AIAnalysisReport.objects.filter(status=AIAnalysisReport.Status.SUCCESS, as_of_report_date__lte=as_of).order_by("-created_at").first() if as_of else None
    context = {"history": history, "positions": positions, "top_increases": oi_ranking(reports, frame=report_frame), "top_decreases": oi_ranking(reports, ascending=True, frame=report_frame), "position_increases": position_ranking(reports, frame=position_frame), "position_decreases": position_ranking(reports, ascending=True, frame=position_frame), "markets": COTReport.objects.values("market_code", "market_name").distinct().order_by("market_name"), "selected_market": market, "as_of": as_of, "as_of_text": as_of_text or (as_of.isoformat() if as_of else ""), "latest_ai": latest_ai, "snapshot": analytics_snapshot(reports, market_code=market, report_frame=report_frame, position_frame=position_frame)}
    context.update(_filter_context(request))
    from django.core.paginator import Paginator
    comparisons = compare_cftc(market=market, as_of=as_of, reports=reports)
    page = Paginator(comparisons, 80).get_page(request.GET.get('page'))
    query = request.GET.copy()
    query.pop('page', None)
    context.update(cftc_comparisons=page.object_list, comparison_page=page, comparison_query=query.urlencode())
    from ingestion.models import BarchartBar
    context['barchart_bars'] = BarchartBar.objects.filter(report_date__lte=as_of).filter(Q(published_at__isnull=True) | Q(published_at__date__lte=as_of)).select_related('mapping__instrument').order_by('-report_date', '-observed_at')[:100]
    return render(request, "cot/analytics.html", context)


def intermarket_api(request):
    as_of_text = request.GET.get('as_of', '').strip()
    try:
        as_of = date.fromisoformat(as_of_text) if as_of_text else None
    except ValueError:
        return JsonResponse({'status': 'INVALID_REQUEST', 'error': 'as_of must be YYYY-MM-DD'}, status=400)
    as_of = min(as_of, timezone.localdate()) if as_of else None
    return JsonResponse(intermarket_snapshot(
        left_series=request.GET.get('left', '').strip(),
        right_series=request.GET.get('right', '').strip(),
        as_of=as_of,
    ))


def intermarket_dashboard(request):
    return render(request, 'cot/intermarket.html', {'snapshot': intermarket_snapshot(), 'curve': curve_snapshot()})


def rolling_correlation_api(request):
    try:
        as_of_text = request.GET.get('as_of', '').strip()
        as_of = date.fromisoformat(as_of_text) if as_of_text else None
        window = int(request.GET.get('window', '21'))
        result = rolling_correlation(left_series=request.GET.get('left', '').strip(),
            right_series=request.GET.get('right', '').strip(), window=window,
            method=request.GET.get('method', 'pearson').strip(),
            as_of=min(as_of, timezone.localdate()) if as_of else None)
    except ValueError as exc:
        return JsonResponse({'status': 'INVALID_REQUEST', 'error': str(exc)}, status=400)
    return JsonResponse(result)


def yield_curve_api(request):
    try:
        as_of_text = request.GET.get('as_of', '').strip()
        as_of = date.fromisoformat(as_of_text) if as_of_text else None
        source_text = request.GET.get('source_id', '').strip()
        source_id = int(source_text) if source_text else None
        if source_id is not None and source_id <= 0:
            raise ValueError
    except ValueError:
        return JsonResponse({'status': 'INVALID_REQUEST', 'error': 'as_of must be YYYY-MM-DD and source_id a positive integer'}, status=400)
    return JsonResponse(curve_snapshot(as_of=min(as_of, timezone.localdate()) if as_of else None, source_id=source_id))


@require_POST
def generate_ai_analysis(request):
    """Generate an AI report from the already stored, verified CFTC snapshot."""
    market = request.POST.get("market", "").strip()
    as_of_text = request.POST.get("as_of", "").strip()
    try:
        as_of = date.fromisoformat(as_of_text) if as_of_text else None
        report = generate_ai_report(as_of_date=as_of, market_code=market)
    except (ValueError, RuntimeError, OSError) as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=400)
    except Exception as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=502)
    return JsonResponse({
        "ok": True,
        "report_id": report.id,
        "model": report.model_name,
        "as_of": report.as_of_report_date.isoformat(),
        "created_at": report.created_at.isoformat(),
        "text": report.response_text,
    })
