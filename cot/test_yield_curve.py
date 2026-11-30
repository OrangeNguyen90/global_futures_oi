from datetime import date, datetime, timezone
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone as django_timezone

from cot.models import DataSource
from cot.yield_curve import curve_snapshot
from ingestion.models import TreasuryYieldObservation
from ingestion.treasury import DATASET


class YieldCurveTests(TestCase):
    def setUp(self):
        self.source = DataSource.objects.create(
            name='Treasury fixture', dataset_code='treasury-fixture', endpoint='https://example.test',
            metadata={'dataset': DATASET, 'units': 'percent per annum'})

    def add(self, series, day, value, source=None, **kwargs):
        return TreasuryYieldObservation.objects.create(
            source=source or self.source, series_code=series, observation_date=day,
            value=value, validation_status='VALIDATED', validated_at=django_timezone.now(), **kwargs)

    def history(self):
        self.add('BC_2YEAR', date(2025, 1, 2), '4')
        self.add('BC_10YEAR', date(2025, 1, 2), '4.5')
        short = self.add('BC_2YEAR', date(2025, 1, 3), '4.1')
        long = self.add('BC_10YEAR', date(2025, 1, 3), '4.8')
        return short, long

    def test_empty_and_missing_validation_time_are_insufficient(self):
        self.assertEqual(curve_snapshot()['spreads']['10y_2y']['status'], 'INSUFFICIENT_DATA')
        self.add('BC_2YEAR', date(2025, 1, 2), '4')
        row = self.add('BC_10YEAR', date(2025, 1, 2), '4.5')
        TreasuryYieldObservation.objects.filter(pk=row.pk).update(validated_at=None)
        self.assertEqual(curve_snapshot()['spreads']['10y_2y']['status'], 'INSUFFICIENT_DATA')

    def test_spread_and_yield_movements(self):
        short, long = self.history()
        cases = [('4.1', '4.8', 'BEAR_STEEPENING'), ('4.3', '4.6', 'BEAR_FLATTENING'),
                 ('3.7', '4.4', 'BULL_STEEPENING'), ('3.9', '4.2', 'BULL_FLATTENING'),
                 ('4.1', '4.4', 'MIXED_FLATTENING')]
        for short_value, long_value, expected in cases:
            with self.subTest(movement=expected):
                TreasuryYieldObservation.objects.filter(pk=short.pk).update(value=short_value)
                TreasuryYieldObservation.objects.filter(pk=long.pk).update(value=long_value)
                item = curve_snapshot()['spreads']['10y_2y']
                self.assertEqual(item['movement'], expected)
                self.assertEqual(Decimal(item['spread_pp']), Decimal(long_value) - Decimal(short_value))
                self.assertEqual(item['publication_times'], [None, None])
                self.assertEqual(set(item['observation_ids']), {short.pk, long.pk})

    def test_availability_and_validation_time_are_conservative(self):
        self.history()
        self.assertEqual(curve_snapshot(as_of=date(2025, 1, 3))['spreads']['10y_2y']['status'], 'INSUFFICIENT_DATA')
        then = datetime(2025, 1, 3, 8, tzinfo=timezone.utc)
        TreasuryYieldObservation.objects.update(collected_at=then, validated_at=then)
        self.assertEqual(curve_snapshot(as_of=date(2025, 1, 3))['spreads']['10y_2y']['status'], 'OK')
        TreasuryYieldObservation.objects.filter(series_code='BC_10YEAR', observation_date=date(2025, 1, 3)).update(
            validated_at=datetime(2025, 1, 4, 8, tzinfo=timezone.utc))
        item = curve_snapshot(as_of=date(2025, 1, 3))['spreads']['10y_2y']
        self.assertEqual(item['date'], '2025-01-02')

    def test_multiple_sources_not_mixed_and_metadata_required(self):
        self.history()
        other = DataSource.objects.create(name='Other fixture', dataset_code='other', endpoint='https://example.test',
                                          metadata={'dataset': DATASET, 'units': 'percent per annum'})
        self.add('BC_10YEAR', date(2025, 1, 3), '4.8', source=other)
        self.assertEqual(curve_snapshot()['spreads']['10y_2y']['status'], 'INSUFFICIENT_DATA')
        self.assertEqual(curve_snapshot(source_id=self.source.pk)['spreads']['10y_2y']['status'], 'OK')
        self.source.metadata = {}
        self.source.save()
        self.assertEqual(curve_snapshot(source_id=self.source.pk)['spreads']['10y_2y']['status'], 'INSUFFICIENT_DATA')

    def test_api_validation_and_dashboard(self):
        self.assertEqual(self.client.get('/api/yield-curve/?as_of=invalid').status_code, 400)
        self.assertEqual(self.client.get('/api/yield-curve/?source_id=-1').status_code, 400)
        self.assertEqual(self.client.get('/api/yield-curve/').json()['spreads']['10y_2y']['status'], 'INSUFFICIENT_DATA')
        self.assertContains(self.client.get('/intermarket/'), 'Đường cong lợi suất Treasury')
