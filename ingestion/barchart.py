"""Licensed daily file ingestion. Never scrape Barchart's protected website."""
from datetime import date, datetime
from decimal import Decimal
import hashlib
import json
from pathlib import Path

import pandas as pd
from django.db import transaction
from django.utils import timezone

from .models import BarchartBar, CollectionJob, InstrumentSourceMapping

ENDPOINT = 'https://ondemand.websol.barchart.com/getHistory.json'


def normalize_bar(row):
    report_date = date.fromisoformat(row['tradingDay'])
    if report_date > timezone.localdate():
        raise ValueError('Future trading date')
    prices = {name: Decimal(row[name].replace(',', '')) for name in ('open', 'high', 'low', 'close')}
    if any(not v.is_finite() or abs(v) >= Decimal('1e18') or v.as_tuple().exponent < -10 for v in prices.values()):
        raise ValueError('Invalid OHLC precision/range')
    if prices['low'] > min(prices.values()) or prices['high'] < max(prices.values()):
        raise ValueError('Inconsistent OHLC range')
    values = dict(prices, report_date=report_date)
    for column, field in (('volume', 'volume'), ('openInterest', 'open_interest')):
        text = row.get(column, '').strip().replace(',', '')
        value = Decimal(text) if text else None
        if value is not None and (not value.is_finite() or value < 0 or value != value.to_integral_value() or value > 9223372036854775807):
            raise ValueError(f'Invalid {column}')
        values[field] = int(value) if value is not None else None
    published = row.get('published_at', '').strip()
    values['published_at'] = datetime.fromisoformat(published.replace('Z', '+00:00')) if published else None
    if values['published_at'] and (timezone.is_naive(values['published_at']) or values['published_at'] > timezone.now()):
        raise ValueError('Publication timestamp must be aware and not future')
    return values


def import_barchart(path, *, license_reference, series_kind):
    if not license_reference.strip() or series_kind not in ('contract', 'continuous'):
        raise ValueError('License reference and explicit series kind required')
    path = Path(path)
    from cot.models import DataSource
    source, _ = DataSource.objects.get_or_create(dataset_code='barchart-history', defaults={
        'name': 'Barchart licensed daily history', 'endpoint': ENDPOINT,
        'license_name': 'Commercial agreement required; per-import entitlement in job metadata',
        'is_enabled': False})
    job = CollectionJob.objects.create(source=source)
    try:
        with path.open('rb') as handle:
            file_hash = hashlib.file_digest(handle, 'sha256').hexdigest()
        job.input_metadata = {'transport': 'file', 'filename': path.name, 'sha256': file_hash,
                              'license_reference': license_reference, 'series_kind': series_kind}
        if path.suffix.lower() == '.csv':
            frame = pd.read_csv(path, dtype=str, keep_default_na=False)
        elif path.suffix.lower() == '.xlsx':
            frame = pd.read_excel(path, engine='openpyxl', dtype=str, keep_default_na=False)
        else:
            raise ValueError('Expected CSV or XLSX')
        frame.columns = [str(c).strip() for c in frame.columns]
        required = {'symbol', 'tradingDay', 'open', 'high', 'low', 'close'}
        if frame.columns.duplicated().any() or not required.issubset(frame.columns):
            raise ValueError('Expected symbol,tradingDay,open,high,low,close headers')
        records = frame.to_dict(orient='records')
        job.seen = len(records)
        mappings = {m.symbol: m for m in InstrumentSourceMapping.objects.filter(
            source=source, verification_status='VERIFIED', verified_at__isnull=False).exclude(evidence_url='')}
        with transaction.atomic():
            for row in records:
                mapping = mappings.get(row['symbol'])
                if mapping is None:
                    raise ValueError('Barchart symbol requires verified mapping and evidence URL')
                values = normalize_bar(row)
                checksum = hashlib.sha256(json.dumps(row, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
                _, created = BarchartBar.objects.get_or_create(mapping=mapping, series_kind=series_kind,
                    report_date=values.pop('report_date'), checksum=checksum,
                    defaults=dict(values, job=job, payload=row))
                job.created += int(created)
        job.status = 'success'
    except Exception as exc:
        job.status, job.error, job.created = 'failed', type(exc).__name__, 0
        raise
    finally:
        job.finished_at = timezone.now()
        job.save()
    return job
