from django.core.management.base import BaseCommand, CommandError
from ingestion.file_import import import_file


class Command(BaseCommand):
    help = 'Import an official Futures Only CFTC CSV/XLSX export into revision storage'

    def add_arguments(self, parser):
        parser.add_argument('dataset', choices=['legacy', 'disaggregated', 'financial'])
        parser.add_argument('path')
        parser.add_argument('--limit', type=int, default=100)

    def handle(self, *args, **options):
        try:
            job = import_file(options['path'], options['dataset'], limit=options['limit'])
        except Exception as exc:
            raise CommandError(f'Import failed ({type(exc).__name__}); inspect CollectionJob') from None
        self.stdout.write(f'job={job.pk} status={job.status} seen={job.seen} new_revisions={job.created}')
