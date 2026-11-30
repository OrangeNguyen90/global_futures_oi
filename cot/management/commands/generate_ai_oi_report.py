from datetime import date

import requests
from django.core.management.base import BaseCommand, CommandError

from cot.ai_analyst import generate_ai_report


class Command(BaseCommand):
    help = "Preview stored OI metrics; AI generation is disabled until evidence can be verified."

    def add_arguments(self, parser):
        parser.add_argument("--market", default="", help="CFTC market code")
        parser.add_argument("--as-of", dest="as_of", default=None, help="Không dùng report_date sau ngày này (YYYY-MM-DD)")
        parser.add_argument("--dry-run", action="store_true", help="Build prompt and metrics without calling or saving Ollama output")

    def handle(self, *args, **options):
        try:
            as_of = date.fromisoformat(options["as_of"]) if options["as_of"] else None
            result = generate_ai_report(as_of_date=as_of, market_code=options["market"], save=not options["dry_run"])
        except (ValueError, RuntimeError, requests.RequestException) as exc:
            raise CommandError(str(exc)) from exc
        if options["dry_run"]:
            self.stdout.write(self.style.SUCCESS(f"DRY-RUN: as_of={result['snapshot']['as_of_report_date']}, source_reports={len(result['snapshot']['report_ids'])}"))
            self.stdout.write(self.style.WARNING(result['warning']))
        else:
            self.stdout.write(self.style.SUCCESS(f"AI report {result.id}: status={result.status}, as_of={result.as_of_report_date}, model={result.model_name}"))
