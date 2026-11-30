"""Source inventory and synchronization status, with distinct dataset counts."""
from datetime import timedelta

from django.db.models import Exists, Max, OuterRef
from django.utils import timezone

from cot.models import COTReport, DataSource, SyncRun
from .models import (BarchartBar, CollectionJob, COTObservation, DataImportBatch,
                     DataQualityLog, ForexPrice, FuturesPrice, OpenInterestRecord,
                     TreasuryYieldObservation)


def _latest(items, attribute):
    return max((item for item in items if item is not None and getattr(item, attribute)),
               key=lambda item: getattr(item, attribute), default=None)


def source_health(source):
    jobs = CollectionJob.objects.filter(source=source)
    syncs = SyncRun.objects.filter(source=source)
    latest = _latest([jobs.order_by('-started_at').first(), syncs.order_by('-started_at').first()], 'started_at')
    successful = _latest([
        jobs.filter(status='success', finished_at__isnull=False).order_by('-finished_at').first(),
        syncs.filter(status='success', finished_at__isnull=False).order_by('-finished_at').first(),
    ], 'finished_at')
    datasets = {}
    for name, query, date_field in (
        ('cot_reports', COTReport.objects.filter(source=source), 'report_date'),
        ('cot_observations', COTObservation.objects.filter(source=source), 'report_date'),
        ('barchart_bars', BarchartBar.objects.filter(mapping__source=source), 'report_date'),
        ('futures_prices', FuturesPrice.objects.filter(contract__source=source), 'observation_date'),
        ('forex_prices', ForexPrice.objects.filter(source=source), 'observation_date'),
        ('treasury_yields', TreasuryYieldObservation.objects.filter(source=source), 'observation_date'),
        ('open_interest', OpenInterestRecord.objects.filter(source=source), 'observation_date'),
    ):
        datasets[name] = {'count': query.count(), 'latest_observation': query.aggregate(value=Max(date_field))['value']}
    dates = [item['latest_observation'] for item in datasets.values() if item['latest_observation']]
    errors = DataQualityLog.objects.filter(source=source, resolved=False).count()
    failures = jobs.filter(status='failed').count() + syncs.filter(status='failed').count()
    latest_observation = max(dates, default=None)
    observation_age = (timezone.localdate() - latest_observation).days if latest_observation else None
    observation_status = 'UNKNOWN' if observation_age is None else ('CURRENT' if 0 <= observation_age <= 14 else 'STALE')
    projected = COTReport.objects.filter(source=source, report_type=OuterRef('report_type'),
                                        market_code=OuterRef('market_code'), report_date=OuterRef('report_date'))
    unprojected = COTObservation.objects.filter(source=source, scope='futures_only', job__status='success').annotate(
        projected=Exists(projected)).filter(projected=False).values('report_type', 'market_code', 'report_date').distinct().count()
    if not source.is_enabled:
        status = 'NOT_CONFIGURED'
    elif latest is None:
        status = 'UNKNOWN'
    elif latest.status == 'failed':
        status = 'FAILED'
    elif latest.status != 'success' or successful is None or errors or not dates:
        status = 'INCOMPLETE'
    elif successful.finished_at < timezone.now() - timedelta(days=7):
        status = 'STALE'
    else:
        status = 'HEALTHY'
    return {
        'source': source, 'status': status, 'last_successful': successful,
        'last_attempted': latest, 'latest_observation': latest_observation,
        'observation_age_days': observation_age, 'observation_status': observation_status,
        'unprojected_keys': unprojected,
        # Keep this legacy field's meaning. Counts may overlap across datasets.
        'record_count': datasets['cot_observations']['count'], 'datasets': datasets,
        'validation_errors': errors, 'api_errors': failures,
        'freshness': (timezone.now() - successful.finished_at).total_seconds() if successful else None,
        'imports': DataImportBatch.objects.filter(source=source).order_by('-created_at')[:10],
    }


def all_source_health():
    return [source_health(source) for source in DataSource.objects.order_by('name')]
