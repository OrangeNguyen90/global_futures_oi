from datetime import date

from django.test import TestCase

from .analytics import chart_history, oi_ranking, report_dataframe
from .models import COTReport, DataSource


class AnalyticsConsistencyTests(TestCase):
    def setUp(self):
        self.source = DataSource.objects.create(name='TEST DATA ONLY', dataset_code='test-only', endpoint='https://example.invalid')

    def report(self, when, oi, *, code='X', source=None):
        return COTReport.objects.create(source=source or self.source, market_code=code, market_name='TEST DATA ONLY',
                                        report_type='legacy', report_date=when, open_interest=oi)

    def test_latest_missing_value_does_not_reuse_old_increase(self):
        self.report(date(2025, 1, 7), 100)
        self.report(date(2025, 1, 14), 150)
        self.report(date(2025, 1, 21), None)
        self.assertEqual(oi_ranking(), [])

    def test_chart_payload_is_bounded_to_six_largest_latest_series(self):
        for index in range(9):
            self.report(date(2025, 1, 7), index + 1, code=str(index))
        rows = chart_history(report_dataframe())
        self.assertEqual(len(rows), 6)
        self.assertEqual({row['market_code'] for row in rows}, {'3', '4', '5', '6', '7', '8'})

    def test_source_filter_applies_to_chart_and_comparisons_and_disabled_data_is_hidden(self):
        other = DataSource.objects.create(name='SECOND TEST SOURCE', dataset_code='test-two', endpoint='https://example.invalid')
        self.report(date(2025, 1, 7), 100)
        self.report(date(2025, 1, 14), 110)
        self.report(date(2025, 1, 7), 1000, source=other)
        self.report(date(2025, 1, 14), 2000, source=other)
        response = self.client.get('/analytics/', {'source': self.source.pk})
        self.assertTrue(response.context['cftc_comparisons'])
        self.assertEqual({row['source'] for row in response.context['cftc_comparisons']}, {self.source.name})
        self.assertEqual({row['source_id'] for row in response.context['history']}, {self.source.pk})
        other.is_enabled = False
        other.save()
        response = self.client.get('/')
        self.assertEqual({row['source_id'] for row in response.context['records']}, {self.source.pk})
