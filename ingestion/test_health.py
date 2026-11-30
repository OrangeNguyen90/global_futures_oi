from datetime import date, timedelta

from django.test import TestCase
from django.utils import timezone

from cot.models import COTReport, DataSource, SyncRun
from .health import source_health
from .models import CollectionJob, TreasuryYieldObservation


class SourceHealthTests(TestCase):
    def setUp(self):
        self.source = DataSource.objects.create(
            name='Test source', dataset_code='health-test', endpoint='https://example.invalid')

    def test_legacy_sync_failure_and_reports_are_visible(self):
        COTReport.objects.create(source=self.source, report_type='legacy',
                                 report_date=date(2026, 1, 6), market_code='X', market_name='X')
        SyncRun.objects.create(source=self.source, status='failed', finished_at=timezone.now())
        result = source_health(self.source)
        self.assertEqual(result['status'], 'FAILED')
        self.assertEqual(result['api_errors'], 1)
        self.assertEqual(result['datasets']['cot_reports']['count'], 1)
        self.assertEqual(result['latest_observation'], date(2026, 1, 6))
        self.assertEqual(result['record_count'], 0)

    def test_later_collector_failure_overrides_earlier_success(self):
        SyncRun.objects.create(source=self.source, status='success', finished_at=timezone.now())
        CollectionJob.objects.create(source=self.source, status='failed', finished_at=timezone.now())
        self.assertEqual(source_health(self.source)['status'], 'FAILED')

    def test_success_without_observations_is_incomplete(self):
        CollectionJob.objects.create(source=self.source, status='success', finished_at=timezone.now())
        self.assertEqual(source_health(self.source)['status'], 'INCOMPLETE')

    def test_yield_inventory_and_stale_sync(self):
        TreasuryYieldObservation.objects.create(source=self.source, series_code='Y',
                                                observation_date=date(2026, 1, 5), value=4)
        SyncRun.objects.create(source=self.source, status='success',
                               finished_at=timezone.now() - timedelta(days=8))
        result = source_health(self.source)
        self.assertEqual(result['status'], 'STALE')
        self.assertEqual(result['datasets']['treasury_yields']['count'], 1)
        self.assertEqual(result['latest_observation'], date(2026, 1, 5))
