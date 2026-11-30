from django.core.management.base import BaseCommand, CommandError

from ingestion.treasury import collect_year, fetch_year


class Command(BaseCommand):
    help = 'Preview U.S. Treasury par-yield data; --save explicitly stores new revisions.'

    def add_arguments(self, parser):
        parser.add_argument('--year', required=True, type=int)
        parser.add_argument('--save', action='store_true')
        parser.add_argument('--license-reference', default='', help='Documented rights/terms reference required when saving')

    def handle(self, *args, **options):
        try:
            if options['save']:
                job = collect_year(options['year'], license_reference=options['license_reference'])
                self.stdout.write(f'job={job.pk} status={job.status} seen={job.seen} created={job.created}')
            else:
                rows, checksum = fetch_year(options['year'])
                dates = [row['observation_date'] for row in rows]
                self.stdout.write(f'preview={len(rows)} first={min(dates)} last={max(dates)} sha256={checksum}')
            self.stdout.write(self.style.WARNING('Publication timestamps unknown; observations are not eligible for time-sensitive analytics.'))
        except Exception as exc:
            raise CommandError(f'Treasury collection failed: {type(exc).__name__}') from exc
