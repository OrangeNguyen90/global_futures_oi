"""Insert verified static snapshots into the dashboard, never overwrite history."""
import hashlib
import json

from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.utils import timezone

from .cme_static import CME_STATIC_URL
from .models import COTPosition, COTReport, DataSource, SyncRun


@transaction.atomic
def sync_snapshots(paths):
    from .management.commands.crawl_cftc import validated_rows
    latest = {}
    for path in paths:
        payload = path.read_bytes()
        rows, publication = validated_rows(payload)
        for row in rows:
            latest[(row['market_code'], row['report_date'])] = (row, publication, path.name,
                hashlib.sha256(payload).hexdigest())
    if not latest:
        raise ValueError('No verified snapshots to import')
    source, _ = DataSource.objects.get_or_create(dataset_code='cftc-cme-static', defaults={
        'name': 'CFTC CME Futures Only (static table)', 'endpoint': CME_STATIC_URL,
        'license_name': 'CFTC public data / U.S. Government work'})
    source = DataSource.objects.select_for_update().get(pk=source.pk)
    if not source.is_enabled or source.endpoint != CME_STATIC_URL:
        raise ValueError('Disabled or mismatched CFTC source')
    run = SyncRun.objects.create(source=source)
    fields = ('market_name', 'open_interest', 'change_in_open_interest', 'noncommercial_long',
              'noncommercial_short', 'commercial_long', 'commercial_short')
    created = 0
    for row, publication, filename, checksum in latest.values():
        values = {field: row.get(field) for field in fields}
        report, new = COTReport.objects.get_or_create(source=source, report_type='legacy',
            market_code=row['market_code'], report_date=row['report_date'], defaults={
                **values, 'publication_date': publication, 'contract_market_name': row['market_name'],
                'raw_payload': json.loads(json.dumps({'row': row, 'file': filename,
                    'sha256': checksum, 'endpoint': CME_STATIC_URL, 'scope': 'futures_only'}, cls=DjangoJSONEncoder))})
        if not new and (any(getattr(report, field) != value for field, value in values.items())
                        or report.publication_date != publication):
            raise ValueError(f'Revision conflict for {row["market_code"]} {row["report_date"]}; historical data unchanged')
        for group in ('noncommercial', 'commercial', 'nonreportable'):
            long, short = row.get(group + '_long'), row.get(group + '_short')
            if new:
                COTPosition.objects.create(report=report, trader_group=group,
                    long_position=long, short_position=short)
            else:
                position = report.positions.filter(trader_group=group).first()
                if position is None or position.long_position != long or position.short_position != short:
                    raise ValueError('Existing position differs; historical data unchanged')
        created += int(new)
    run.records_seen = len(latest)
    run.records_created = created
    run.status = 'success'
    run.finished_at = timezone.now()
    run.save()
    return run
