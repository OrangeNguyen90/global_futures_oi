"""U.S. Treasury public par-yield XML ingestion, with conservative availability.

Treasury's feed has an observation date but no verified per-observation release
time. Its Atom ``updated`` field is not treated as a publication timestamp.
"""
from datetime import date
from decimal import Decimal, InvalidOperation
import hashlib
import xml.etree.ElementTree as ET

import requests
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from cot.models import DataSource
from .models import CollectionJob, TreasuryYieldObservation

ENDPOINT = 'https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml'
DOCUMENTATION = 'https://home.treasury.gov/treasury-daily-interest-rate-xml-feed'
DATASET = 'daily_treasury_yield_curve'
SERIES = ('BC_3MONTH', 'BC_2YEAR', 'BC_5YEAR', 'BC_10YEAR', 'BC_30YEAR')
ATOM = '{http://www.w3.org/2005/Atom}'
DATA = '{http://schemas.microsoft.com/ado/2007/08/dataservices}'
META = '{http://schemas.microsoft.com/ado/2007/08/dataservices/metadata}'
MAX_BYTES = 5 * 1024 * 1024


def parse_feed(payload, *, year):
    """Return observations, without inventing a release time or missing tenor."""
    if not isinstance(payload, bytes) or len(payload) > MAX_BYTES:
        raise ValueError('Invalid feed payload size or type')
    if b'<!DOCTYPE' in payload.upper() or b'<!ENTITY' in payload.upper():
        raise ValueError('DTD and entity declarations are not accepted')
    try:
        root = ET.fromstring(payload)
    except ET.ParseError as exc:
        raise ValueError('Invalid Treasury XML') from exc
    if root.tag != ATOM + 'feed':
        raise ValueError('Expected Treasury Atom feed')
    results, dates = [], set()
    for entry in root.findall(ATOM + 'entry'):
        props = entry.find('.//' + META + 'properties')
        if props is None:
            raise ValueError('Entry missing properties')
        children = list(props)
        tags = [element.tag for element in children]
        if len(tags) != len(set(tags)):
            raise ValueError('Duplicate Treasury field')
        date_text = props.findtext(DATA + 'NEW_DATE', '')
        try:
            day = date.fromisoformat(date_text[:10])
        except ValueError as exc:
            raise ValueError('Invalid observation date') from exc
        if day.year != year or day > timezone.localdate() or day in dates:
            raise ValueError('Unexpected, future, or duplicate observation date')
        dates.add(day)
        for series in SERIES:
            element = props.find(DATA + series)
            if element is None or element.get(META + 'null') == 'true' or not (element.text or '').strip():
                continue
            try:
                value = Decimal(element.text.strip())
            except InvalidOperation as exc:
                raise ValueError('Invalid Treasury yield') from exc
            if not value.is_finite() or abs(value) >= Decimal('1e12') or value.as_tuple().exponent < -8:
                raise ValueError('Treasury yield outside supported precision or range')
            results.append({'series_code': series, 'observation_date': day, 'value': value})
    if not dates or not results:
        raise ValueError('Treasury feed contains no usable observations')
    return results


def fetch_year(year, *, session=None):
    if not 1990 <= year <= timezone.localdate().year:
        raise ValueError('Year outside documented Treasury coverage')
    session = session or requests.Session()
    with session.get(ENDPOINT, params={'data': DATASET, 'field_tdr_date_value': str(year)},
                     timeout=30, stream=True) as response:
        response.raise_for_status()
        chunks, size = [], 0
        for chunk in response.iter_content(65536):
            size += len(chunk)
            if size > MAX_BYTES:
                raise ValueError('Treasury response exceeds size limit')
            chunks.append(chunk)
    payload = b''.join(chunks)
    return parse_feed(payload, year=year), hashlib.sha256(payload).hexdigest()


def collect_year(year, *, license_reference, session=None):
    """Save new revisions; unknown release timestamps stay NULL, never guessed."""
    if not license_reference or not license_reference.strip():
        raise ValueError('A documented source-use rights reference is required')
    source, _ = DataSource.objects.get_or_create(dataset_code='treasury-par-yield', defaults={
        'name': 'U.S. Treasury daily par yield curve', 'endpoint': ENDPOINT,
        'license_name': 'U.S. Treasury public data; reuse license not independently verified',
        'metadata': {'documentation': DOCUMENTATION, 'dataset': DATASET, 'frequency': 'daily',
                     'units': 'percent per annum', 'publication_timestamp': 'unknown',
                     'revision_policy': 'feed does not provide historical vintages; preserve observed changes'},
    })
    if not source.is_enabled:
        raise ValueError('Source is disabled')
    if (source.endpoint != ENDPOINT or not isinstance(source.metadata, dict)
            or source.metadata.get('dataset') != DATASET
            or source.metadata.get('units') != 'percent per annum'):
        raise ValueError('Existing source metadata is incompatible with the Treasury feed')
    job = CollectionJob.objects.create(source=source)
    try:
        rows, checksum = fetch_year(year, session=session)
        job.seen = len(rows)
        job.input_metadata = {'transport': 'https', 'dataset': DATASET, 'year': year,
                              'sha256': checksum, 'publication_timestamp': 'unknown',
                              'license_reference': license_reference.strip()}
        with transaction.atomic():
            # Serialize revisions for this source, including concurrent collector runs.
            DataSource.objects.select_for_update().get(pk=source.pk)
            for row in rows:
                history = TreasuryYieldObservation.objects.filter(source=source, series_code=row['series_code'],
                                                                  observation_date=row['observation_date'])
                latest = history.order_by('-revision').first()
                if latest is not None and latest.value == row['value']:
                    continue
                revision = (history.aggregate(n=Max('revision'))['n'] or 0) + 1
                TreasuryYieldObservation.objects.create(
                    source=source, **row, revision=revision, publication_timestamp=None,
                    validation_status='VALIDATED', validated_at=timezone.now(), lineage={'job_id': job.pk, 'sha256': checksum,
                    'units': 'percent per annum', 'publication_timestamp': 'unknown'})
                job.created += 1
        job.status = 'success'
    except Exception as exc:
        job.status, job.created, job.error = 'failed', 0, type(exc).__name__
        raise
    finally:
        job.finished_at = timezone.now()
        job.save()
    return job
