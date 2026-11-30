from datetime import date
from django.test import TestCase, override_settings
from .models import COTReport, COTPosition, DataSource
from .comparisons import compare_cftc


class ComparisonTests(TestCase):
    def setUp(self):
        self.source = DataSource.objects.create(name='Fixture CFTC', dataset_code='fixture', endpoint='https://example.invalid')

    def report(self, day, oi, report_type='legacy', publication_date=None):
        return COTReport.objects.create(source=self.source, market_code='001', market_name='Fixture',
            report_type=report_type, report_date=day, publication_date=publication_date, open_interest=oi)

    def test_calendar_asof_dates_and_zero(self):
        self.report(date(2026, 1, 6), 0)
        self.report(date(2026, 1, 27), 100)
        self.report(date(2026, 2, 10), 120)
        now = self.report(date(2026, 2, 17), 150)
        COTPosition.objects.create(report=now, trader_group='commercial', long_position=50, short_position=90)
        rows = compare_cftc(as_of=date(2026, 2, 17))
        oi = {r['horizon']: r for r in rows if r['metric'] == 'Open Interest'}
        self.assertEqual(oi['1 tuần']['delta'], 30)
        self.assertEqual(oi['20 ngày']['previous_date'], date(2026, 1, 27))
        self.assertEqual(oi['20 ngày']['lag_days'], 1)
        self.assertIsNone(oi['40 ngày']['percent'])
        self.assertIsNone(next(r for r in rows if r['metric'].endswith('Net'))['delta'])

    def test_report_type_publication_and_stale_are_separate(self):
        self.report(date(2026, 1, 6), 100)
        self.report(date(2026, 2, 17), 150)
        self.report(date(2026, 2, 10), 999, publication_date=date(2026, 2, 20))
        self.report(date(2026, 2, 17), 500, report_type='tff')
        rows = compare_cftc(as_of=date(2026, 2, 17))
        self.assertIsNone(next(r for r in rows if r['report_type'] == 'tff')['delta'])
        weekly = next(r for r in rows if r['report_type'] == 'legacy' and r['horizon'] == '1 tuần')
        self.assertEqual(weekly['status'], 'stale')
        self.assertIsNone(weekly['delta'])

    @override_settings(ALLOWED_HOSTS=['testserver'])
    def test_dashboard_shows_comparison_and_barchart_empty_state(self):
        self.report(date(2026, 1, 6), 100)
        response = self.client.get('/analytics/?market=001&as_of=2026-01-06')
        self.assertContains(response, '20 ngày')
        self.assertContains(response, 'Chưa có dữ liệu Barchart')

    def test_source_identity_does_not_cross_match(self):
        self.report(date(2026, 2, 10), 100)
        self.report(date(2026, 2, 17), 150)
        other = DataSource.objects.create(name='Other fixture', dataset_code='other', endpoint='https://example.invalid')
        COTReport.objects.create(source=other, market_code='001', market_name='Fixture',
            report_type='legacy', report_date=date(2026, 2, 17), open_interest=999)
        rows = compare_cftc(as_of=date(2026, 2, 17))
        self.assertIsNone(next(r for r in rows if r['source'] == 'Other fixture')['delta'])
        row = next(r for r in rows if r['source'] == 'Fixture CFTC' and r['horizon'] == '1 tuần')
        self.assertEqual(row['delta'], 50)

    @override_settings(ALLOWED_HOSTS=['testserver'])
    def test_major_oi_change_is_highlighted_only_for_valid_comparisons(self):
        self.report(date(2026, 2, 10), 100)
        self.report(date(2026, 2, 17), 110)
        self.report(date(2026, 2, 24), 104)
        response = self.client.get('/analytics/?market=001&as_of=2026-02-17')
        self.assertContains(response, '<mark><strong>10,00%</strong></mark>', html=True)
        response = self.client.get('/analytics/?market=001&as_of=2026-02-24')
        self.assertNotContains(response, '<mark><strong>-5,45%</strong></mark>', html=True)
        self.assertContains(response, '-5,45')

    @override_settings(ALLOWED_HOSTS=['testserver'])
    def test_dashboard_highlights_large_drop_without_listing_it_as_increase(self):
        self.report(date(2026, 2, 10), 100)
        self.report(date(2026, 2, 17), 90)
        response = self.client.get('/?market=001')
        self.assertContains(response, '<mark><strong>-10,00%</strong></mark>', html=True)
        self.assertContains(response, 'OI giảm mạnh nhất')
        self.assertContains(response, 'OI tăng mạnh nhất')
        self.assertEqual(response.context['top_increases'], [])
        self.assertEqual(len(response.context['top_decreases']), 1)
