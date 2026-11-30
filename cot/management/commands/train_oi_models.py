import json
from datetime import datetime

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from cot.ml_research import run_experiment, verified_history
from cot.models import DataSource


class Command(BaseCommand):
    help = 'Evaluate RF + two-hidden-layer MLP on revalidated CFTC revisions in the database'

    def add_arguments(self, parser):
        parser.add_argument('--source-id', type=int, required=True)
        parser.add_argument('--market', required=True)
        parser.add_argument('--report-type', choices=['legacy', 'disaggregated', 'tff'], required=True)
        parser.add_argument('--cutoff', help='Aware ISO timestamp; observations after this time are excluded')
        parser.add_argument('--dry-run', action='store_true', help='Validate data coverage without fitting or saving')

    def handle(self, *args, **options):
        try:
            source = DataSource.objects.get(pk=options['source_id'])
            cutoff = datetime.fromisoformat(options['cutoff']) if options['cutoff'] else timezone.now()
            if options['dry_run']:
                from cot.ml_research import supervised_samples
                history, lineage, fingerprint = verified_history(source, options['market'], options['report_type'], cutoff)
                _, targets, _ = supervised_samples(history)
                result = {'dry_run': True, 'sample_count': len(targets), 'dataset_fingerprint': fingerprint,
                          'lineage': lineage}
            else:
                experiment = run_experiment(source, options['market'], options['report_type'], cutoff=cutoff)
                result = {'experiment_id': experiment.pk, **experiment.result}
        except (ValueError, DataSource.DoesNotExist) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
