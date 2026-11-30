from django.core.management.base import BaseCommand, CommandError

from cot.cme_static import download_and_sync_cme


class Command(BaseCommand):
    help = "Download and synchronize the official CFTC CME Futures Only static table."

    def add_arguments(self, parser):
        parser.add_argument("--timeout", type=int, default=None)

    def handle(self, *args, **options):
        try:
            run = download_and_sync_cme(timeout=options["timeout"])
        except Exception as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(
            f"CME sync {run.status}: seen={run.records_seen}, created={run.records_created}, updated={run.records_updated}"
        ))
