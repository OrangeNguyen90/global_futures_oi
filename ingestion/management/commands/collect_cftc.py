from django.core.management.base import BaseCommand, CommandError
from ingestion.service import collect


class Command(BaseCommand):
    help = 'Collect CFTC revisions and atomically update their dashboard projection'

    def add_arguments(self, parser):
        parser.add_argument('dataset', choices=['legacy', 'disaggregated', 'financial'])
        parser.add_argument('--limit', type=int, default=100)
        parser.add_argument('--since', help='Inclusive report date YYYY-MM-DD; overlap to detect revisions')
        parser.add_argument('--market', help='Explicit CFTC market code; enables bounded history for one series')

    def handle(self, *args, **options):
        try:
            job = collect(options['dataset'], limit=options['limit'], since=options['since'], market=options['market'])
        except Exception as exc:
            response = getattr(exc, 'response', None)
            status = f', HTTP {response.status_code}' if response is not None else ''
            raise CommandError(f'Collection failed ({type(exc).__name__}{status}); inspect CollectionJob') from None
        self.stdout.write(f'job={job.pk} status={job.status} seen={job.seen} new_revisions={job.created}')
