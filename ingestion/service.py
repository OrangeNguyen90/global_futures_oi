import hashlib
import json
from decimal import Decimal, InvalidOperation

from django.core.serializers.json import DjangoJSONEncoder
from django.db import IntegrityError, transaction
from django.utils import timezone

from cot.models import COTPosition, COTReport, DataSource
from cot.services import DATASETS, normalize_row
from .connectors import CFTCConnector
from .models import CollectionJob, COTObservation


class CollectionInProgress(ValueError):
    pass


def payload_checksum(row):
    return hashlib.sha256(json.dumps(row, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def normalize(row, source, dataset):
    if not row.get('cftc_contract_market_code') or not row.get('market_and_exchange_names'):
        raise ValueError('Missing explicit CFTC market identity')
    values = normalize_row(row, source, dataset)
    values.pop('source')
    values.pop('raw_payload')
    for key, raw in row.items():
        if ('positions_' in key or key == 'open_interest_all') and raw not in (None, ''):
            try:
                value = Decimal(str(raw).replace(',', ''))
            except InvalidOperation:
                raise ValueError(f'Invalid numeric position: {key}') from None
            if not value.is_finite() or value < 0:
                raise ValueError(f'Invalid nonnegative position: {key}')
    if values['open_interest'] is None:
        raise ValueError('Missing open interest')
    for field in ('open_interest', 'noncommercial_long', 'noncommercial_short', 'commercial_long', 'commercial_short'):
        value = values.get(field)
        if value is not None and (not value.is_finite() or value < 0):
            raise ValueError(f'Invalid nonnegative value: {field}')
    if values['publication_date'] and values['publication_date'] < values['report_date']:
        raise ValueError('Publication precedes report date')
    if values['publication_date'] is None and any(row.get(key) not in (None, '') for key in (
            'publication_date', 'published_date', 'publication_date_as_yyyy_mm_dd')):
        raise ValueError('Explicit publication date is invalid')
    change = values.get('change_in_open_interest')
    if change is not None and not change.is_finite():
        raise ValueError('Change in open interest must be finite')
    return json.loads(json.dumps(values, cls=DjangoJSONEncoder))


def project_observation(observation):
    """Update the dashboard projection atomically, keeping the revision ledger intact."""
    values = dict(observation.normalized)
    positions = values.pop('positions')
    report_date = values.pop('report_date')
    market_code = values.pop('market_code')
    report, created = COTReport.objects.update_or_create(
        source=observation.source, report_type=observation.report_type,
        market_code=market_code, report_date=report_date,
        defaults={**values, 'raw_payload': observation.payload})
    present = []
    for group, position in positions.items():
        if position['long_position'] is not None or position['short_position'] is not None:
            COTPosition.objects.update_or_create(report=report, trader_group=group, defaults=position)
            present.append(group)
    report.positions.exclude(trader_group__in=present).delete()
    return created


def collect(dataset='legacy', *, limit=100, since=None, market=None, connector=None):
    connector = connector or CFTCConnector(dataset)
    if connector.dataset != dataset:
        raise ValueError('Connector dataset mismatch')
    source, _ = DataSource.objects.get_or_create(dataset_code=connector.code, defaults={
        'name': DATASETS[dataset][0], 'endpoint': connector.endpoint,
        'license_name': connector.get_status()['license']})
    try:
        with transaction.atomic():
            source = DataSource.objects.select_for_update().get(pk=source.pk)
            if not source.is_enabled or source.endpoint != connector.endpoint:
                raise ValueError('Source is disabled or endpoint does not match')
            if CollectionJob.objects.filter(source=source, status='running').exists():
                raise CollectionInProgress('A collection job is already running')
            job = CollectionJob.objects.create(source=source)
    except IntegrityError as exc:
        raise CollectionInProgress('A collection job is already running') from exc
    try:
        job.input_metadata = connector.input_metadata() if hasattr(connector, 'input_metadata') else {'transport': 'https', 'endpoint': connector.endpoint}
        fetch_options = {'since': since, 'limit': limit}
        if market:
            fetch_options['market'] = market
        job.input_metadata['filters'] = {'since': str(since) if since else None, 'market': market, 'limit': limit}
        rows = connector.fetch_historical(**fetch_options)
        job.seen = len(rows)
        with transaction.atomic():
            batch_keys = {}
            projected = {'created': 0, 'updated': 0}
            for row in rows:
                values = normalize(row, source, dataset)
                checksum = payload_checksum(row)
                key = (values['market_code'], values['report_date'])
                if key in batch_keys and batch_keys[key] != checksum:
                    raise ValueError('Conflicting revisions in the same batch')
                batch_keys[key] = checksum
                observation, created = COTObservation.objects.get_or_create(
                    source=source, report_type={'financial': 'tff'}.get(dataset, dataset),
                    scope='futures_only', market_code=values['market_code'],
                    report_date=values['report_date'], checksum=checksum,
                    defaults={'job': job, 'publication_date': values['publication_date'],
                              'payload': row, 'normalized': values})
                job.created += int(created)
                # A repeated old payload must not revert a newer saved revision.
                latest = COTObservation.objects.filter(
                    source=source, report_type=observation.report_type,
                    scope='futures_only', market_code=observation.market_code,
                    report_date=observation.report_date).order_by('-observed_at', '-pk').first()
                was_created = project_observation(latest)
                projected['created' if was_created else 'updated'] += 1
            job.input_metadata['projection'] = projected
            job.status = 'success'
            job.finished_at = timezone.now()
            job.save()
    except Exception as exc:
        job.status = 'failed'
        job.created = 0
        # Do not persist URLs, credentials or server response bodies from exceptions.
        job.error = type(exc).__name__
        raise
    finally:
        job.finished_at = timezone.now()
        job.save()
    return job


def observations_as_of(timestamp):
    """Conservative PIT: historical publication alone cannot backdate a revision."""
    if timezone.is_naive(timestamp):
        raise ValueError('An aware UTC-compatible timestamp is required')
    return COTObservation.objects.filter(observed_at__lte=timestamp).order_by('observed_at', 'pk')
