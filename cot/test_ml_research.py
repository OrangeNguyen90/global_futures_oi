from datetime import date, timedelta
from io import StringIO
from unittest.mock import Mock
import json

import numpy as np
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, SimpleTestCase
from django.utils import timezone

from ingestion.connectors import CFTCConnector
from ingestion.models import COTObservation, CollectionJob
from ingestion.service import collect
from .ml_research import evaluate, run_experiment, supervised_samples, verified_history
from .models import COTReport, DataSource, MLExperiment


def fixture_rows(count=110):
    # Explicit TEST DATA ONLY; synthetic inputs never enter application seed data.
    return [{'report_date_as_yyyy_mm_dd': (date(2021, 1, 5) + timedelta(weeks=i)).isoformat(),
             'publication_date': (date(2021, 1, 8) + timedelta(weeks=i)).isoformat(),
             'cftc_contract_market_code': 'TEST', 'market_and_exchange_names': 'TEST DATA ONLY',
             'open_interest_all': str(10000 + 10 * i + int(200 * np.sin(i / 4)))}
            for i in range(count)]


class VerifiedResearchTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        connector = CFTCConnector('financial')
        connector.fetch_historical = Mock(return_value=fixture_rows())
        cls.source = collect('financial', limit=110, connector=connector).source

    def test_verified_database_manifest_and_conservative_cutoff(self):
        history, lineage, fingerprint = verified_history(self.source, 'TEST', 'tff', timezone.now())
        self.assertEqual(len(history), 110)
        self.assertEqual(len(lineage['revisions']), 110)
        self.assertEqual(len(fingerprint), 64)
        before = COTObservation.objects.earliest('observed_at').observed_at - timedelta(seconds=1)
        self.assertEqual(verified_history(self.source, 'TEST', 'tff', before)[0], [])
        with self.assertRaises(ValueError):
            verified_history(self.source, 'TEST', 'tff', timezone.now().replace(tzinfo=None))

    def test_tampered_checksum_or_normalization_fails_closed(self):
        row = COTObservation.objects.first()
        COTObservation.objects.filter(pk=row.pk).update(checksum='0' * 64)
        with self.assertRaisesRegex(ValueError, 'Checksum'):
            verified_history(self.source, 'TEST', 'tff', timezone.now())
        self.assertFalse(MLExperiment.objects.exists())

    def test_tampered_normalization_fails_closed(self):
        row = COTObservation.objects.first()
        values = {**row.normalized, 'open_interest': '999999'}
        COTObservation.objects.filter(pk=row.pk).update(normalized=values)
        with self.assertRaisesRegex(ValueError, 'Checksum'):
            verified_history(self.source, 'TEST', 'tff', timezone.now())

    def test_failed_jobs_and_unknown_sources_are_excluded(self):
        CollectionJob.objects.filter(source=self.source).update(status='failed')
        self.assertEqual(verified_history(self.source, 'TEST', 'tff', timezone.now())[0], [])
        self.source.endpoint = 'https://example.invalid/unverified'
        with self.assertRaises(ValueError):
            verified_history(self.source, 'TEST', 'tff', timezone.now())

    def test_current_reports_without_revision_evidence_are_never_training_inputs(self):
        COTObservation.objects.all().delete()
        self.assertTrue(COTReport.objects.exists())
        result = run_experiment(self.source, 'TEST', 'tff')
        self.assertEqual(result.status, 'INSUFFICIENT_DATA')
        self.assertEqual(result.result['sample_count'], 0)
        self.assertNotIn('holdout_metrics', result.result)
        self.assertEqual(result.observation_ids, [])

    def test_dry_run_does_not_train_or_save_and_page_requires_staff_to_run(self):
        output = StringIO()
        call_command('train_oi_models', source_id=self.source.pk, market='TEST', report_type='tff',
                     dry_run=True, stdout=output)
        self.assertTrue(json.loads(output.getvalue())['dry_run'])
        self.assertFalse(MLExperiment.objects.exists())
        self.assertEqual(self.client.get('/research/').status_code, 200)
        self.assertEqual(self.client.post('/research/train/', {'series': f'{self.source.pk}|tff|TEST'}).status_code, 302)
        self.assertFalse(MLExperiment.objects.exists())
        user = get_user_model().objects.create_user(username='reader')
        self.client.force_login(user)
        self.client.post('/research/train/', {'series': f'{self.source.pk}|tff|TEST'})
        self.assertFalse(MLExperiment.objects.exists())

    def test_full_run_persists_real_metrics_and_read_only_page(self):
        experiment = run_experiment(self.source, 'TEST', 'tff')
        self.assertEqual(experiment.status, 'READY')
        self.assertEqual(len(experiment.observation_ids), 110)
        result = experiment.result
        self.assertEqual(result['validation_mode'], 'retrospective_report_order')
        self.assertLess(result['last_training_target'], result['first_holdout_feature'])
        for fold in result['folds']:
            self.assertLess(fold['last_train_target'], fold['first_validation_feature'])
        self.assertEqual(set(result['holdout_metrics']), {'baseline', 'random_forest', 'deep_mlp', 'ensemble'})
        self.assertFalse(result['forecast']['is_observed_fact'])
        self.assertEqual(result['forecast']['feature_report_date'], fixture_rows()[-1]['report_date_as_yyyy_mm_dd'])
        response = self.client.get(f'/research/?run={experiment.pk}')
        self.assertContains(response, 'không phải dữ liệu quan sát')
        self.assertContains(response, experiment.dataset_fingerprint)


class TemporalFeatureTests(SimpleTestCase):
    def history(self, count=110):
        return [{'date': date.fromisoformat(row['report_date_as_yyyy_mm_dd']),
                 'oi': float(row['open_interest_all']), 'id': index}
                for index, row in enumerate(fixture_rows(count))]

    def test_features_are_unchanged_when_future_targets_change(self):
        history = self.history()
        x, y, dates = supervised_samples(history)
        history[9] = {**history[9], 'oi': history[9]['oi'] * 2}
        changed_x, changed_y, _ = supervised_samples(history)
        np.testing.assert_array_equal(x[0], changed_x[0])
        self.assertNotEqual(y[0], changed_y[0])
        self.assertLess(dates[0]['feature_date'], dates[0]['target_date'])

    def test_gap_is_not_interpolated_and_invalid_windows_are_skipped(self):
        history = self.history(30)
        complete = len(supervised_samples(history)[1])
        del history[15]
        incomplete = len(supervised_samples(history)[1])
        self.assertLess(incomplete, complete - 1)

    def test_short_history_does_not_produce_forecasts(self):
        result = evaluate(self.history(10))
        self.assertEqual(result['status'], 'INSUFFICIENT_DATA')
        self.assertEqual(result['sample_count'], 1)
        self.assertNotIn('forecast', result)

    def test_zero_change_is_represented_honestly_in_direction_accuracy(self):
        from .ml_research import _scores
        self.assertEqual(_scores(np.array([0., 1., -1.]), np.zeros(3))['direction_accuracy'], 1 / 3)
