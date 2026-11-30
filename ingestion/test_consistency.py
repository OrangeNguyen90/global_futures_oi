from datetime import timedelta
from io import StringIO
from unittest.mock import Mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase, SimpleTestCase, override_settings
from django.utils import timezone

from cot.models import COTReport, SyncRun
from cot.services import sync_dataset
from .connectors import CFTCConnector
from .health import source_health
from .models import CollectionJob, COTObservation
from .service import CollectionInProgress, collect


class ProjectionConsistencyTests(TestCase):
    row = {'report_date_as_yyyy_mm_dd': '2025-01-07', 'publication_date': '2025-01-10',
           'cftc_contract_market_code': 'TEST', 'market_and_exchange_names': 'TEST DATA ONLY',
           'open_interest_all': '1000', 'comm_positions_long_all': '100',
           'comm_positions_short_all': '120'}

    def connector(self, rows):
        connector = CFTCConnector()
        connector.fetch_historical = Mock(return_value=rows)
        return connector

    def test_projection_and_ledger_commit_together_and_older_revision_cannot_revert(self):
        job = collect(connector=self.connector([self.row]))
        self.assertEqual(COTReport.objects.get().report_type, 'legacy')
        self.assertEqual(COTReport.objects.get().publication_date.isoformat(), '2025-01-10')
        collect(connector=self.connector([dict(self.row, open_interest_all='1200')]))
        collect(connector=self.connector([self.row]))
        self.assertEqual(COTObservation.objects.count(), 2)
        self.assertEqual(COTReport.objects.get().open_interest, 1200)
        self.assertEqual(job.input_metadata['projection']['created'], 1)

    def test_conflicting_batch_rolls_back_ledger_positions_and_projection(self):
        collect(connector=self.connector([self.row]))
        bad = dict(self.row, open_interest_all='-1')
        with self.assertRaises(ValueError):
            collect(connector=self.connector([dict(self.row, open_interest_all='1200'), bad]))
        self.assertEqual(COTReport.objects.get().open_interest, 1000)
        self.assertEqual(COTObservation.objects.count(), 1)
        self.assertEqual(CollectionJob.objects.latest('pk').status, 'failed')

    def test_two_different_revisions_in_one_batch_are_rejected(self):
        with self.assertRaisesRegex(ValueError, 'Conflicting revisions'):
            collect(connector=self.connector([self.row, dict(self.row, open_interest_all='1200')]))
        self.assertFalse(COTReport.objects.exists())
        self.assertFalse(COTObservation.objects.exists())

    def test_invalid_numeric_positions_return_a_validation_error(self):
        with self.assertRaises(ValueError):
            collect(connector=self.connector([dict(self.row, comm_positions_long_all='not-a-number')]))
        self.assertFalse(COTObservation.objects.exists())

    def test_explicit_invalid_publication_is_not_treated_as_unknown(self):
        with self.assertRaises(ValueError):
            collect(connector=self.connector([dict(self.row, publication_date='2025-99-99')]))
        self.assertFalse(COTObservation.objects.exists())

    def test_active_job_reservation_and_database_constraint_prevent_duplicate(self):
        source = collect(connector=self.connector([])).source
        CollectionJob.objects.create(source=source)
        connector = self.connector([self.row])
        with self.assertRaises(CollectionInProgress):
            collect(connector=connector)
        connector.fetch_historical.assert_not_called()
        with self.assertRaises(IntegrityError), transaction.atomic():
            CollectionJob.objects.create(source=source)

    def test_removed_positions_do_not_survive_revision(self):
        collect(connector=self.connector([self.row]))
        revised = {key: value for key, value in self.row.items() if not key.startswith('comm_positions_')}
        collect(connector=self.connector([revised]))
        self.assertFalse(COTReport.objects.get().positions.exists())

    def test_legacy_sync_path_records_revisions_and_correct_financial_report_type(self):
        sync_dataset('financial', client=Mock(fetch=Mock(return_value=[self.row])))
        self.assertEqual(COTReport.objects.get().report_type, 'tff')
        self.assertEqual(COTObservation.objects.get().report_type, 'tff')
        self.assertEqual(SyncRun.objects.get().status, 'success')

    def test_rebuild_dry_run_and_repair_use_existing_revisions(self):
        source = collect(connector=self.connector([self.row])).source
        COTReport.objects.all().delete()
        self.assertEqual(source_health(source)['unprojected_keys'], 1)
        call_command('rebuild_cot_projection', source_id=source.pk, dry_run=True, stdout=StringIO())
        self.assertFalse(COTReport.objects.exists())
        call_command('rebuild_cot_projection', source_id=source.pk, stdout=StringIO())
        self.assertEqual(COTReport.objects.get().open_interest, 1000)
        self.assertEqual(COTObservation.objects.count(), 1)
        self.assertEqual(source_health(source)['unprojected_keys'], 0)

    def test_recent_sync_does_not_hide_old_observation(self):
        source = collect(connector=self.connector([self.row])).source
        health = source_health(source)
        self.assertEqual(health['status'], 'HEALTHY')
        self.assertEqual(health['observation_status'], 'STALE')
        self.assertGreater(health['observation_age_days'], 14)

    def test_collector_rejects_invalid_dataset_and_requires_staff(self):
        self.assertEqual(self.client.post('/data-health/run-cftc/', {'dataset': 'bad'}).status_code, 302)
        user = get_user_model().objects.create_user(username='operator', is_staff=True)
        self.client.force_login(user)
        self.assertEqual(self.client.post('/data-health/run-cftc/', {'dataset': 'bad'}).status_code, 400)


class ConnectorRequestTests(SimpleTestCase):
    @override_settings(CFTC_API_PAGE_SIZE=2, CFTC_API_TIMEOUT_SECONDS=7, CFTC_USER_AGENT='Futures-Test')
    def test_market_filter_pagination_and_settings_are_used(self):
        session = Mock()
        session.headers = {}
        first, second = Mock(), Mock()
        first.json.return_value = [{'cftc_contract_market_code': '090741'}] * 2
        second.json.return_value = [{'cftc_contract_market_code': '090741'}]
        session.get.side_effect = [first, second]
        connector = CFTCConnector('financial', session=session)
        self.assertEqual(len(connector.fetch_historical(limit=3, since='2020-01-01', market='090741')), 3)
        calls = session.get.call_args_list
        self.assertEqual(calls[0].kwargs['params']['$offset'], 0)
        self.assertEqual(calls[1].kwargs['params']['$offset'], 2)
        self.assertEqual(calls[1].kwargs['params']['$limit'], 1)
        self.assertIn("cftc_contract_market_code = '090741'", calls[0].kwargs['params']['$where'])
        self.assertEqual(calls[0].kwargs['timeout'], (10, 7))
        self.assertEqual(session.headers['User-Agent'], 'Futures-Test')

    def test_query_fragments_cannot_be_injected_through_market(self):
        session = Mock()
        connector = CFTCConnector('financial', session=session)
        with self.assertRaises(ValueError):
            connector.fetch_historical(market="X' OR 1=1")
        session.get.assert_not_called()
