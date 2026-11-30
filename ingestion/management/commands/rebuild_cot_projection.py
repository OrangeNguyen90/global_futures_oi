from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from cot.models import DataSource
from cot.services import DATASETS, CFTCClient
from ingestion.models import CollectionJob, COTObservation
from ingestion.service import CollectionInProgress, normalize, payload_checksum, project_observation


class Command(BaseCommand):
    help = 'Revalidate successful database revisions and rebuild their COT dashboard projection atomically'

    def add_arguments(self, parser):
        parser.add_argument('--source-id', type=int, required=True)
        parser.add_argument('--dry-run', action='store_true')

    def handle(self, *args, **options):
        try:
            with transaction.atomic():
                source = DataSource.objects.select_for_update().get(pk=options['source_id'])
                dataset = next((key for key, (_, code) in DATASETS.items() if code == source.dataset_code), None)
                if not dataset or not source.is_enabled or not source.license_name or source.endpoint != f'{CFTCClient.base_url}/{source.dataset_code}.json':
                    raise ValueError('Nguồn chưa đáp ứng điều kiện xác minh')
                if CollectionJob.objects.filter(source=source, status='running').exists():
                    raise CollectionInProgress('Nguồn đang đồng bộ; thử lại sau')
                observations = COTObservation.objects.filter(source=source, scope='futures_only', job__status='success').select_related('job').order_by('observed_at', 'pk')
                latest = {}
                for row in observations.iterator():
                    latest[(row.report_type, row.market_code, row.report_date)] = row
                # Validate all rows before changing any projection.
                for row in latest.values():
                    if (row.report_type != {'financial': 'tff'}.get(dataset, dataset)
                            or row.job.source_id != source.pk or row.job.finished_at is None
                            or payload_checksum(row.payload) != row.checksum
                            or normalize(row.payload, source, dataset) != row.normalized
                            or row.normalized['market_code'] != row.market_code
                            or row.normalized['report_date'] != row.report_date.isoformat()
                            or row.normalized['publication_date'] != (row.publication_date.isoformat() if row.publication_date else None)):
                        raise ValueError(f'Phiên bản {row.pk} không vượt qua xác minh')
                if not options['dry_run']:
                    for row in latest.values():
                        project_observation(row)
                self.stdout.write(f"{'DRY RUN' if options['dry_run'] else 'REBUILT'}: {len(latest)} kỳ; không thay đổi bảng phiên bản gốc")
        except (ValueError, DataSource.DoesNotExist) as exc:
            raise CommandError(str(exc)) from exc
