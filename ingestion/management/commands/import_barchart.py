from django.core.management.base import BaseCommand, CommandError
from ingestion.barchart import import_barchart


class Command(BaseCommand):
    help = 'Import licensed Barchart daily CSV/XLSX with verified symbol mappings'

    def add_arguments(self, parser):
        parser.add_argument('path')
        parser.add_argument('--license-reference', required=True)
        parser.add_argument('--series-kind', choices=['contract', 'continuous'], required=True)

    def handle(self, *args, **options):
        try:
            job = import_barchart(options['path'], license_reference=options['license_reference'], series_kind=options['series_kind'])
        except Exception as exc:
            raise CommandError(f'Barchart import failed ({type(exc).__name__}); verify headers, license and mappings') from None
        self.stdout.write(f'job={job.pk} status={job.status} seen={job.seen} new_revisions={job.created}')
