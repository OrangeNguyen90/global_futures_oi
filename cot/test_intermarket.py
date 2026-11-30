from datetime import date, datetime, timedelta, timezone
from statistics import correlation as pearson

from django.test import TestCase

from cot.intermarket import correlation, rolling_correlation, snapshot
from cot.models import DataSource
from ingestion.models import Instrument, FuturesContract, FuturesPrice, TreasuryYieldObservation


class IntermarketAnalyticsTests(TestCase):
    def setUp(self):
        self.source = DataSource.objects.create(name='Test yield source', dataset_code='test-yield', endpoint='https://example.test/yield', license_name='fixture')

    def test_empty_database_is_explicitly_insufficient(self):
        result = snapshot(left_series='ES', right_series='DGS10')
        self.assertEqual(result['correlation']['status'], 'INSUFFICIENT_DATA')
        self.assertEqual(result['available_price_series'], [])
        self.assertEqual(result['available_yield_series'], [])

    def test_unvalidated_observations_are_not_used(self):
        instrument = Instrument.objects.create(market_id='ES', name='Fixture', asset_class='futures')
        contract = FuturesContract.objects.create(instrument=instrument, source=self.source, source_identifier='fixture', contract_code='ESH26')
        FuturesPrice.objects.create(contract=contract, observation_date=date(2026, 1, 1), close='100', validation_status='UNVALIDATED')
        TreasuryYieldObservation.objects.create(source=self.source, series_code='DGS10', observation_date=date(2026, 1, 1), value='4', validation_status='UNVALIDATED')
        self.assertEqual(correlation(left_series='ES', right_series='DGS10')['status'], 'INSUFFICIENT_DATA')

    def test_api_and_dashboard_empty_state(self):
        self.assertEqual(self.client.get('/api/intermarket/?left=ES&right=DGS10').json()['correlation']['status'], 'INSUFFICIENT_DATA')
        self.assertContains(self.client.get('/intermarket/'), 'INSUFFICIENT_DATA')

    def make_history(self):
        instrument = Instrument.objects.create(market_id='ES', name='Fixture', asset_class='futures')
        contract = FuturesContract.objects.create(instrument=instrument, source=self.source, source_identifier='fixture', contract_code='ESH25', validation_status='VALIDATED')
        start = date(2025, 1, 1)
        for i in range(21):
            day = start + timedelta(days=i)
            published = datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc)
            price = FuturesPrice.objects.create(contract=contract, observation_date=day, close=100 + i * i, publication_timestamp=published, validation_status='VALIDATED')
            yield_row = TreasuryYieldObservation.objects.create(source=self.source, series_code='DGS10', observation_date=day, value=2 + i * i / 100, publication_timestamp=published, validation_status='VALIDATED', validated_at=published)
            FuturesPrice.objects.filter(pk=price.pk).update(collected_at=published)
            TreasuryYieldObservation.objects.filter(pk=yield_row.pk).update(collected_at=published)
        return contract

    def test_publication_and_collection_are_required_as_of(self):
        self.make_history()
        cutoff = date(2025, 1, 21)
        FuturesPrice.objects.filter(observation_date=cutoff).update(publication_timestamp=None)
        result = correlation(left_series='ES', right_series='DGS10', as_of=cutoff)
        self.assertEqual(result['status'], 'INSUFFICIENT_DATA')
        self.assertEqual(result['samples'], 19)
        FuturesPrice.objects.filter(observation_date=cutoff).update(publication_timestamp=datetime(2025, 1, 21, tzinfo=timezone.utc), collected_at=datetime(2025, 1, 22, tzinfo=timezone.utc))
        self.assertEqual(correlation(left_series='ES', right_series='DGS10', as_of=cutoff)['samples'], 19)

    def test_revisions_do_not_duplicate_dates(self):
        contract = self.make_history()
        row = FuturesPrice.objects.create(contract=contract, observation_date=date(2025, 1, 21), close=510, revision=2, publication_timestamp=datetime(2025, 1, 21, tzinfo=timezone.utc), validation_status='VALIDATED')
        FuturesPrice.objects.filter(pk=row.pk).update(collected_at=datetime(2025, 1, 21, tzinfo=timezone.utc))
        result = correlation(left_series='ES', right_series='DGS10', as_of=date(2025, 1, 21))
        self.assertEqual(result['status'], 'OK')
        self.assertEqual(result['samples'], 20)

    def test_multiple_contracts_and_sources_are_not_silently_combined(self):
        contract = self.make_history()
        other = FuturesContract.objects.create(instrument=contract.instrument, source=self.source, source_identifier='other', contract_code='ESM25', validation_status='VALIDATED')
        row = FuturesPrice.objects.create(contract=other, observation_date=date(2025, 1, 21), close=101, publication_timestamp=datetime(2025, 1, 21, tzinfo=timezone.utc), validation_status='VALIDATED')
        FuturesPrice.objects.filter(pk=row.pk).update(collected_at=datetime(2025, 1, 21, tzinfo=timezone.utc))
        result = correlation(left_series='ES', right_series='DGS10', as_of=date(2025, 1, 21))
        self.assertEqual(result['status'], 'INSUFFICIENT_DATA')
        self.assertIn('contract', result['reason'])

    def test_constant_yield_has_no_correlation(self):
        self.make_history()
        TreasuryYieldObservation.objects.update(value=4)
        result = correlation(left_series='ES', right_series='DGS10', as_of=date(2025, 1, 21))
        self.assertEqual(result['status'], 'INSUFFICIENT_DATA')
        self.assertIsNone(result['value'])

    def test_yield_changes_are_absolute_not_percentage_changes(self):
        self.make_history()
        result = correlation(left_series='ES', right_series='DGS10', as_of=date(2025, 1, 21))
        price_returns = [(i * i - (i - 1) ** 2) / (100 + (i - 1) ** 2) for i in range(1, 21)]
        yield_changes = [(i * i - (i - 1) ** 2) / 100 for i in range(1, 21)]
        self.assertAlmostEqual(result['value'], pearson(price_returns, yield_changes), places=7)
        self.assertEqual(result['method'], 'pearson_price_return_vs_yield_change')

    def test_later_revision_is_excluded_from_as_of(self):
        contract = self.make_history()
        original = correlation(left_series='ES', right_series='DGS10', as_of=date(2025, 1, 21))
        row = FuturesPrice.objects.create(contract=contract, observation_date=date(2025, 1, 21), close=10000, revision=2, publication_timestamp=datetime(2025, 1, 22, tzinfo=timezone.utc), validation_status='VALIDATED')
        FuturesPrice.objects.filter(pk=row.pk).update(collected_at=datetime(2025, 1, 22, tzinfo=timezone.utc))
        self.assertEqual(correlation(left_series='ES', right_series='DGS10', as_of=date(2025, 1, 21)), original)

    def test_identically_named_yields_from_multiple_sources_are_rejected(self):
        self.make_history()
        source = DataSource.objects.create(name='Second fixture', dataset_code='fixture-two', endpoint='https://example.test/other', license_name='fixture')
        row = TreasuryYieldObservation.objects.create(source=source, series_code='DGS10', observation_date=date(2025, 1, 21), value=4, publication_timestamp=datetime(2025, 1, 21, tzinfo=timezone.utc), validation_status='VALIDATED', validated_at=datetime(2025, 1, 21, tzinfo=timezone.utc))
        TreasuryYieldObservation.objects.filter(pk=row.pk).update(collected_at=datetime(2025, 1, 21, tzinfo=timezone.utc))
        result = correlation(left_series='ES', right_series='DGS10', as_of=date(2025, 1, 21))
        self.assertEqual(result['status'], 'INSUFFICIENT_DATA')
        self.assertIn('sources', result['reason'])

    def test_yields_must_have_been_validated_by_the_cutoff(self):
        self.make_history()
        latest = TreasuryYieldObservation.objects.get(observation_date=date(2025, 1, 21))
        TreasuryYieldObservation.objects.filter(pk=latest.pk).update(validated_at=None)
        self.assertEqual(correlation(left_series='ES', right_series='DGS10', as_of=date(2025, 1, 21))['samples'], 19)
        TreasuryYieldObservation.objects.filter(pk=latest.pk).update(validated_at=datetime(2025, 1, 22, tzinfo=timezone.utc))
        self.assertEqual(rolling_correlation(left_series='ES', right_series='DGS10', as_of=date(2025, 1, 21), window=20)['samples'], 19)

    def test_rolling_pearson_and_spearman_use_aligned_changes(self):
        self.make_history()
        arguments = dict(left_series='ES', right_series='DGS10', as_of=date(2025, 1, 21), window=20)
        result = rolling_correlation(**arguments)
        self.assertEqual(result['status'], 'OK')
        self.assertEqual(len(result['points']), 1)
        self.assertEqual(result['points'][0]['date'], '2025-01-21')
        self.assertEqual(result['points'][0]['value'], correlation(left_series='ES', right_series='DGS10', as_of=date(2025, 1, 21))['value'])
        rank_result = rolling_correlation(**arguments, method='spearman')
        self.assertEqual(rank_result['status'], 'OK')
        self.assertNotEqual(rank_result['points'][0]['value'], result['points'][0]['value'])
        self.assertEqual(rolling_correlation(**dict(arguments, window=21))['status'], 'INSUFFICIENT_DATA')

    def test_rolling_constant_series_and_bad_parameters_fail_closed(self):
        self.make_history()
        TreasuryYieldObservation.objects.update(value=4)
        result = rolling_correlation(left_series='ES', right_series='DGS10', as_of=date(2025, 1, 21), window=20)
        self.assertEqual(result['status'], 'INSUFFICIENT_DATA')
        self.assertIsNone(result['points'][-1]['value'])
        self.assertEqual(self.client.get('/api/intermarket/rolling/?window=19').status_code, 400)
        self.assertEqual(self.client.get('/api/intermarket/rolling/?method=bogus').status_code, 400)
