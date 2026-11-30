"""TEST DATA: isolated database, no production changes."""
from datetime import date
from django.test import TestCase
from .analytics import cot_change, position_dataframe
from .comparisons import compare_cftc
from .models import DataSource, COTReport, COTPosition


class COTHighlightTests(TestCase):
    def test_thresholds_zero_missing_and_signed_net(self):
        self.assertTrue(cot_change(110, 100)['major'])
        self.assertTrue(cot_change(90, 100)['major'])
        self.assertFalse(cot_change(109, 100)['major'])
        self.assertFalse(cot_change(10, 0)['major'])
        self.assertFalse(cot_change(None, 100)['major'])
        self.assertTrue(cot_change(20, -30, net=True, previous_oi=1000)['major'])
        self.assertFalse(cot_change(20, -30, net=True, previous_oi=0)['major'])

    def test_group_isolation_gaps_and_rendered_highlights(self):
        source = DataSource.objects.create(name='TEST DATA', dataset_code='test-highlight', endpoint='https://example.invalid')
        for day, long, short in ((date(2026, 1, 6), 100, 100), (date(2026, 1, 13), 150, 90), (date(2026, 2, 17), 300, 10)):
            report = COTReport.objects.create(source=source, report_type='legacy', report_date=day,
                market_code='TEST', market_name='TEST DATA', open_interest=1000)
            COTPosition.objects.create(report=report, trader_group='commercial', long_position=long, short_position=short)
        frame = position_dataframe()
        self.assertFalse(frame.iloc[0].long_major)
        self.assertTrue(frame.iloc[1].long_major)
        self.assertTrue(frame.iloc[1].short_major)
        self.assertTrue(frame.iloc[1].net_major)
        self.assertFalse(frame.iloc[2].long_major)
        rows = compare_cftc(as_of=date(2026, 1, 13))
        self.assertTrue(next(r for r in rows if r['metric'].endswith('Long') and r['horizon'] == '1 tuần')['major_cot_change'])
        response = self.client.get('/analytics/?as_of=2026-01-13')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'đpt')
        self.assertTrue(response.context['positions'][0]['long_major'])
        self.assertContains(response, '<mark><strong>150,0</strong></mark>', html=True)
        self.assertEqual(self.client.get('/').status_code, 200)
        other = COTReport.objects.create(source=source, report_type='tff', report_date=date(2026, 1, 20),
            market_code='TEST', market_name='TEST DATA', open_interest=1000)
        COTPosition.objects.create(report=other, trader_group='commercial', long_position=500, short_position=10)
        self.assertFalse(position_dataframe().query('report_type == "tff"').iloc[0].long_major)
