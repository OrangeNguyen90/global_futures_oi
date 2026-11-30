from datetime import date, datetime, timedelta, timezone as utc
from unittest.mock import Mock, patch

import numpy as np
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from ingestion.connectors import CFTCConnector
from ingestion.models import COTObservation
from ingestion.service import collect
from .intermarket_research import (VERSION, classify_market, classify_market_detail, describe_pair, evaluate_pair,
                                   load_pair, supervised_pair)
from .models import MLExperiment


def history(count=110, *, name='GOLD - TEST DATA ONLY', start=date(2024, 1, 2), multiplier=1.01):
    # Synthetic TEST DATA ONLY; never inserted into a non-test database.
    return [{'date': start + timedelta(weeks=i), 'oi': 10000 * multiplier ** i,
             'id': i + 1, 'market_name': name, 'publication_date': None}
            for i in range(count)]


def fake_predictions(x_train, y_train, x_test, *, pair_value=1.0, warn=False):
    count = len(x_test)
    return ({'baseline': np.zeros(count),
             'single_random_forest': np.full(count, .5),
             'single_deep_mlp': np.full(count, .4),
             'single_ensemble': np.full(count, .45),
             'pair_random_forest': np.full(count, pair_value),
             'pair_deep_mlp': np.full(count, .2),
             'pair_ensemble': np.full(count, .3)}, ['fixture warning'] if warn else [])


class PairCalculationTests(SimpleTestCase):
    def test_classification_is_explicit_and_ambiguous_names_are_unclassified(self):
        self.assertEqual(classify_market('GOLD - TEST'), 'Kim loại')
        self.assertEqual(classify_market('CANADIAN DOLLAR - TEST'), 'Tiền tệ')
        self.assertEqual(classify_market('GOLD AND CRUDE OIL - TEST'), 'Chưa phân loại')
        self.assertEqual(classify_market('UNRECOGNIZED - TEST'), 'Chưa phân loại')
        self.assertEqual(classify_market_detail('CORN - TEST'), ('Nông sản và chăn nuôi', 'Ngũ cốc'))
        self.assertEqual(classify_market_detail('GOLD AND COPPER - TEST'), ('Kim loại', 'Chưa xác định'))

    def test_signal_includes_evidence_highlights_and_historical_status(self):
        now = timezone.now()
        start = timezone.localtime(now).date() - timedelta(days=7)
        primary = history(2, name='GOLD - TEST', start=start, multiplier=1.12)
        peer = history(2, name='CORN - TEST', start=start, multiplier=.98)
        result = describe_pair(primary, peer, cutoff=now)
        self.assertEqual(result['status'], 'OK')
        self.assertEqual(result['outlook'], 'Phân kỳ OI')
        self.assertAlmostEqual(result['primary']['change_pct'], 12)
        self.assertTrue(result['primary']['highlight'])
        self.assertFalse(result['peer']['highlight'])
        self.assertEqual(result['primary']['previous_observation_id'], 1)
        self.assertEqual(result['primary']['observation_id'], 2)
        self.assertIsNone(result['primary']['publication_date'])
        self.assertIsNone(result['correlation'])
        self.assertEqual(describe_pair(primary, peer, cutoff=now + timedelta(days=15))['status'], 'HISTORICAL')
        peer.append({**peer[-1], 'date': peer[-1]['date'] + timedelta(days=7)})
        self.assertEqual(describe_pair(primary, peer, cutoff=now)['status'], 'HISTORICAL')

    def test_gaps_are_not_filled_and_constant_returns_do_not_create_correlation(self):
        primary = history(21)
        peer = history(21, multiplier=1.02)
        # Exactly constant OI, rather than approximately constant floating-point returns.
        primary = [{**item, 'oi': 10000} for item in primary]
        result = describe_pair(primary, peer, cutoff=timezone.now())
        self.assertIsNone(result['correlation'])
        del peer[-2]
        self.assertEqual(describe_pair(primary, peer, cutoff=timezone.now())['status'], 'INSUFFICIENT_DATA')

    def test_exact_classification_boundaries_use_decimal_values(self):
        primary = history(2)
        peer = history(2)
        primary[0]['oi_exact'], primary[1]['oi_exact'] = '100.0000', '90.0000'
        peer[0]['oi_exact'], peer[1]['oi_exact'] = '100.0000', '101.0000'
        result = describe_pair(primary, peer, cutoff=timezone.now())
        self.assertEqual(result['primary']['change_pct'], -10)
        self.assertTrue(result['primary']['highlight'])
        self.assertEqual(result['peer']['direction'], 'Tăng OI')
        self.assertEqual(result['outlook'], 'Phân kỳ OI')

    def test_rolling_correlation_uses_twenty_consecutive_weekly_oi_changes(self):
        primary, peer = history(21), history(21)
        for i in range(21):
            primary[i]['oi'] = 10000 + i * i * 10
            peer[i]['oi'] = 20000 + i * i * 20
        result = describe_pair(primary, peer, cutoff=timezone.now())
        self.assertEqual(result['correlation']['weeks'], 20)
        self.assertAlmostEqual(result['correlation']['value'], 1)
        del peer[5]
        self.assertIsNone(describe_pair(primary, peer, cutoff=timezone.now())['correlation'])

    def test_features_end_before_target_and_missing_periods_reduce_samples(self):
        primary, peer = history(30), history(30, multiplier=1.02)
        x, y, dates = supervised_pair(primary, peer)
        modified_primary = [dict(row) for row in primary]
        modified_peer = [dict(row) for row in peer]
        modified_primary[9]['oi'] *= 2
        modified_peer[9]['oi'] *= 2
        changed_x, changed_y, _ = supervised_pair(modified_primary, modified_peer)
        np.testing.assert_array_equal(x[0], changed_x[0])
        self.assertNotEqual(y[0], changed_y[0])
        self.assertLess(dates[0]['feature_date'], dates[0]['target_date'])
        del peer[15]
        self.assertLess(len(supervised_pair(primary, peer)[1]), len(y) - 1)

    def test_small_samples_produce_no_prediction(self):
        result = evaluate_pair(history(10), history(10, multiplier=1.02))
        self.assertEqual(result['status'], 'INSUFFICIENT_DATA')
        self.assertEqual(result['sample_count'], 1)
        self.assertNotIn('forecast', result)

    def test_selection_is_based_on_cv_and_fails_when_holdout_does_not_beat_single(self):
        calls = []

        def fit(*args):
            calls.append(True)
            return fake_predictions(*args, pair_value=2.0 if len(calls) == 4 else 1.0)

        with patch('cot.intermarket_research._both_predictions', side_effect=fit):
            result = evaluate_pair(history(), history(multiplier=1.02))
        self.assertEqual(result['candidate'], 'pair_random_forest')
        self.assertFalse(result['acceptance_gate_passed'])
        self.assertIsNone(result['forecast'])
        self.assertEqual(len(calls), 4)
        self.assertLess(result['last_training_target'], result['first_holdout_feature'])
        for fold in result['folds']:
            self.assertLess(fold['last_train_target'], fold['first_validation_feature'])

    def test_accepted_pair_forecast_is_labeled_as_estimate_and_warnings_block_it(self):
        with patch('cot.intermarket_research._both_predictions', side_effect=fake_predictions):
            result = evaluate_pair(history(), history(multiplier=1.02))
        self.assertTrue(result['acceptance_gate_passed'])
        self.assertFalse(result['forecast']['is_observed_fact'])
        self.assertEqual(result['forecast']['model'], 'pair_random_forest')
        with patch('cot.intermarket_research._both_predictions', side_effect=lambda *args: fake_predictions(*args, warn=True)):
            warned = evaluate_pair(history(), history(multiplier=1.02))
        self.assertFalse(warned['acceptance_gate_passed'])
        self.assertIsNone(warned['forecast'])

    def test_real_models_compare_single_and_pair_on_same_holdout(self):
        primary, peer = history(100), history(100, multiplier=1.02)
        for i, row in enumerate(primary):
            row['oi'] += 50 * np.sin(i / 3)
        result = evaluate_pair(primary, peer)
        self.assertEqual(result['status'], 'READY')
        self.assertEqual(len(result['holdout_metrics']), 7)
        self.assertIn('pair_deep_mlp', result['holdout_metrics'])
        self.assertIn('single_deep_mlp', result['holdout_metrics'])
        if result['acceptance_gate_passed']:
            mae = result['holdout_metrics'][result['candidate']]['mae_pp']
            self.assertLess(mae, min(value['mae_pp'] for key, value in result['holdout_metrics'].items()
                                     if not key.startswith('pair_')))


class PairViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        connector = CFTCConnector('financial')
        rows = []
        for i in range(12):
            day = (date(2024, 1, 2) + timedelta(weeks=i)).isoformat()
            for code, name, oi in (('TEST_A', 'GOLD - TEST DATA ONLY', 10000 + 200 * i),
                                   ('TEST_B', 'CORN - TEST DATA ONLY', 10000 - 150 * i)):
                rows.append({'report_date_as_yyyy_mm_dd': day, 'cftc_contract_market_code': code,
                             'market_and_exchange_names': name, 'open_interest_all': str(oi)})
        connector.fetch_historical = Mock(return_value=rows)
        cls.source = collect('financial', limit=len(rows), connector=connector).source
        cls.selection = {'primary': f'{cls.source.pk}|tff|TEST_A', 'peer': f'{cls.source.pk}|tff|TEST_B'}

    def test_preview_uses_revalidated_revisions_and_shows_historical_evidence(self):
        response = self.client.get('/intermarket/research/', self.selection)
        self.assertContains(response, 'Phân kỳ OI')
        self.assertContains(response, 'Ảnh chụp lịch sử')
        self.assertContains(response, 'Kim loại')
        self.assertContains(response, 'Nông sản và chăn nuôi')
        self.assertContains(response, 'Chưa biết')
        self.assertContains(response, 'TEST_A · Traders in Financial Futures · TFF')

    def test_corrupt_peer_revision_fails_closed(self):
        COTObservation.objects.filter(market_code='TEST_B').update(checksum='0' * 64)
        with self.assertRaisesRegex(ValueError, 'Checksum'):
            load_pair(self.source, 'TEST_A', 'tff', self.source, 'TEST_B', 'tff', cutoff=timezone.now())
        response = self.client.get('/intermarket/research/', self.selection)
        self.assertContains(response, 'Không thể xác minh cặp dữ liệu')
        self.assertNotContains(response, 'Phân kỳ OI')

    def test_staff_only_training_saves_lineage_and_does_not_mix_single_series_history(self):
        self.client.post('/intermarket/research/train/', self.selection)
        self.assertFalse(MLExperiment.objects.exists())
        user = get_user_model().objects.create_user(username='analyst', is_staff=True)
        self.client.force_login(user)
        response = self.client.post('/intermarket/research/train/', self.selection)
        self.assertEqual(response.status_code, 302)
        run = MLExperiment.objects.get()
        self.assertEqual(run.methodology_version, VERSION)
        self.assertEqual(run.status, 'INSUFFICIENT_DATA')
        self.assertEqual(run.result['sample_count'], 3)
        self.assertEqual(len(run.observation_ids), 24)
        self.assertEqual(run.result['lineage']['peer']['market_code'], 'TEST_B')
        self.assertEqual(len(run.dataset_fingerprint), 64)
        self.assertContains(self.client.get(response.url), 'Cần 80 mẫu cặp hợp lệ')
        self.assertNotContains(self.client.get('/research/'), f'#{run.pk}')

    def test_same_market_and_forged_choices_are_rejected(self):
        invalid = {'primary': self.selection['primary'], 'peer': self.selection['primary']}
        self.assertContains(self.client.get('/intermarket/research/', invalid), 'hai mã thị trường khác nhau')
        invalid['peer'] = '999|tff|FAKE'
        self.assertContains(self.client.get('/intermarket/research/', invalid), 'chọn một lựa chọn hợp lệ', status_code=200)

    def test_staff_runs_real_models_and_ready_page_shows_comparable_metrics(self):
        connector = CFTCConnector('financial')
        rows = []
        for i in range(12, 100):
            day = (date(2024, 1, 2) + timedelta(weeks=i)).isoformat()
            for code, name, oi in (('TEST_A', 'GOLD - TEST DATA ONLY', 10000 + 200 * i),
                                   ('TEST_B', 'CORN - TEST DATA ONLY', 10000 + 100 * i)):
                rows.append({'report_date_as_yyyy_mm_dd': day, 'cftc_contract_market_code': code,
                             'market_and_exchange_names': name, 'open_interest_all': str(oi)})
        connector.fetch_historical = Mock(return_value=rows)
        collect('financial', limit=len(rows), connector=connector)
        user = get_user_model().objects.create_user(username='model_admin', is_staff=True)
        self.client.force_login(user)
        response = self.client.post('/intermarket/research/train/', self.selection)
        run = MLExperiment.objects.get()
        self.assertEqual(run.status, 'READY')
        self.assertEqual(run.result['sample_count'], 91)
        page = self.client.get(response.url)
        self.assertContains(page, 'MLP · liên thị trường')
        self.assertContains(page, 'MLP · một thị trường')
        self.assertContains(page, 'Sai số trên tập kiểm định cuối')
        self.assertContains(page, run.dataset_fingerprint)
