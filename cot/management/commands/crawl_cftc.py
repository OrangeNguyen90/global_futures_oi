"""File-only CFTC snapshots and calendar-day comparisons; no database writes."""
import csv
import hashlib
import json
import os
from datetime import timedelta
from pathlib import Path

import requests
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.core.serializers.json import DjangoJSONEncoder
from django.utils import timezone

from cot.cme_static import CME_STATIC_URL, parse_cme_static_report


def validated_rows(payload):
    text = payload.decode('utf-8-sig')
    rows, publication = parse_cme_static_report(text)
    if not rows or text.count('Code-') != len(rows):
        raise ValueError('Empty, blocked or partially parsed CFTC report')
    keys = [(r['market_code'], r['report_date']) for r in rows]
    if len(keys) != len(set(keys)):
        raise ValueError('Duplicate market/date')
    for row in rows:
        if row['report_date'] > timezone.now().date() or row['open_interest'] < 0:
            raise ValueError('Invalid observation date/open interest')
        if any(v is not None and v < 0 for v in row['commitments']):
            raise ValueError('Negative commitments')
    return rows, publication


def comparisons(history):
    """history maps (market code, observation date) to latest saved revision."""
    output = []
    latest_date = max(day for _, day in history)
    for (code, day), current in sorted(history.items()):
        if day != latest_date:
            continue
        for days in (20, 40):
            target = day - timedelta(days=days)
            candidates = [d for c, d in history if c == code and d <= target]
            previous_date = max(candidates) if candidates else None
            lag = (target - previous_date).days if previous_date else None
            usable = lag is not None and lag <= 7
            old = history[(code, previous_date)] if usable else {}
            for metric in ('open_interest', 'noncommercial_long', 'noncommercial_short',
                           'commercial_long', 'commercial_short', 'nonreportable_long', 'nonreportable_short'):
                now, before = current.get(metric), old.get(metric)
                delta = now - before if now is not None and before is not None else None
                output.append(dict(market_code=code, market_name=current['market_name'],
                    current_date=day, horizon_days=days, target_date=target,
                    previous_date=previous_date, lag_days=lag, metric=metric,
                    current=now, previous=before, delta=delta,
                    percent=delta / before * 100 if delta is not None and before else None,
                    status='matched' if usable else ('stale' if previous_date else 'missing')))
    return output


def data_checksum(payload):
    rows, publication = validated_rows(payload)
    normalized = json.dumps([sorted(rows, key=lambda r: (r['market_code'], r['report_date'])), publication],
                            cls=DjangoJSONEncoder, sort_keys=True)
    return hashlib.sha256(normalized.encode('utf-8')).hexdigest()


def atomic_write(path, text):
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(text, encoding='utf-8')
    temporary.replace(path)


class Command(BaseCommand):
    help = 'Save new CFTC CME Futures Only snapshots and compare 20/40 calendar days (no DB writes).'

    def add_arguments(self, parser):
        parser.add_argument('--output-dir', type=Path, default=settings.BASE_DIR / 'data' / 'cfc' / 'raw')
        parser.add_argument('--offline', action='store_true', help='Only rebuild comparisons from saved snapshots')
        parser.add_argument('--timeout', type=int, default=45)
        parser.add_argument('--sync-dashboard', action='store_true', help='Insert saved reports into PostgreSQL; reject historical revisions')

    def handle(self, *args, **options):
        directory = options['output_dir']
        directory.mkdir(parents=True, exist_ok=True)
        lock = directory / '.crawl_cftc.lock'
        try:
            descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            raise CommandError('Another crawl is running; inspect lock before manual removal') from None
        try:
            os.close(descriptor)
            self.crawl(directory, options)
        except (requests.RequestException, ValueError, OSError) as exc:
            raise CommandError(f'Crawl failed: {type(exc).__name__}: {exc}') from None
        finally:
            lock.unlink()

    def crawl(self, directory, options):
        paths = sorted(directory.glob('deacmesf_*.htm'), key=lambda p: (p.stat().st_mtime_ns, p.name))
        hashes = {data_checksum(p.read_bytes()) for p in paths}
        status = 'OFFLINE'
        if not options['offline']:
            response = requests.get(CME_STATIC_URL, timeout=options['timeout'],
                                    headers={'User-Agent': settings.CFTC_USER_AGENT})
            response.raise_for_status()
            payload = response.content
            rows, publication = validated_rows(payload)
            checksum = hashlib.sha256(payload).hexdigest()
            now = timezone.now()
            semantic_checksum = data_checksum(payload)
            status = 'UNCHANGED' if semantic_checksum in hashes else 'NEW_SNAPSHOT'
            if status == 'NEW_SNAPSHOT':
                path = directory / f'deacmesf_{now:%Y%m%dT%H%M%S%fZ}_{checksum[:12]}.htm'
                with path.open('xb') as handle:
                    handle.write(payload)
                metadata = dict(endpoint=CME_STATIC_URL, source='CFTC', report_type='Legacy',
                    scope='Futures Only', license='CFTC public data / U.S. Government work',
                    raw_file=path.name, sha256=checksum, data_sha256=semantic_checksum, collected_at=now,
                    observation_dates=sorted({r['report_date'] for r in rows}),
                    publication_date=publication, source_timestamp=response.headers.get('Last-Modified'),
                    sync_status=status, record_count=len(rows), database_imported=False)
                atomic_write(path.with_suffix('.metadata.json'), json.dumps(metadata, cls=DjangoJSONEncoder, indent=2))
                paths.append(path)
            atomic_write(directory / 'crawl_status.json', json.dumps(dict(endpoint=CME_STATIC_URL,
                checked_at=now, status=status, sha256=checksum), cls=DjangoJSONEncoder, indent=2))
        history = {}
        for path in paths:
            rows, _ = validated_rows(path.read_bytes())
            for row in rows:
                history[(row['market_code'], row['report_date'])] = row
        if not history:
            raise ValueError('No valid local CFTC snapshots')
        result = comparisons(history)
        atomic_write(directory / 'cftc_comparison_20_40.json', json.dumps(result, cls=DjangoJSONEncoder, indent=2))
        from io import StringIO
        buffer = StringIO(newline='')
        writer = csv.DictWriter(buffer, fieldnames=list(result[0]))
        writer.writeheader()
        writer.writerows(result)
        atomic_write(directory / 'cftc_comparison_20_40.csv', buffer.getvalue())
        database_status = 'No database writes.'
        if options.get('sync_dashboard'):
            from cot.snapshot_sync import sync_snapshots
            run = sync_snapshots(paths)
            database_status = f'Dashboard: {run.records_created} new reports; {run.records_seen - run.records_created} unchanged.'
        self.stdout.write(f'{status}: {len(paths)} snapshots; {len(result)} comparison rows; '
                          f'{sum(r["status"] == "matched" for r in result)} matched. {database_status}')
