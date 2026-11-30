import json
import re

from django.test import TestCase

from .models import AIAnalysisReport, COTReport, DataSource


class DashboardEvidenceTests(TestCase):
    def test_chart_preserves_series_identity_and_escapes_market_names(self):
        source_a = DataSource.objects.create(name='Source A', dataset_code='source-a', endpoint='https://example.test/a')
        source_b = DataSource.objects.create(name='Source B', dataset_code='source-b', endpoint='https://example.test/b')
        for source, report_type, code, name in [
            (source_a, 'legacy', 'A', '</script><script>alert(1)</script>'),
            (source_a, 'tff', 'A', 'Market A'),
            (source_b, 'legacy', 'B', 'Market B'),
        ]:
            COTReport.objects.create(source=source, report_type=report_type, report_date='2026-01-06',
                                     market_code=code, market_name=name, open_interest=100)
        for path in ('/', '/analytics/'):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200)
            html = response.content.decode()
            match = re.search(r'<script id="oi-history-data" type="application/json">(.*?)</script>', html)
            self.assertIsNotNone(match)
            self.assertNotIn('</script><script>alert(1)', match.group(1))
            rows = json.loads(match.group(1))
            self.assertEqual({(r['source_id'], r['report_type'], r['market_code']) for r in rows},
                             {(source_a.pk, 'legacy', 'A'), (source_a.pk, 'tff', 'A'), (source_b.pk, 'legacy', 'B')})
            self.assertContains(response, 'JSON.stringify([row.source_id, row.report_type, row.market_code])')

    def test_ai_report_hidden_and_point_in_time_limit_explained(self):
        AIAnalysisReport.objects.create(as_of_report_date='2026-01-01', model_name='fixture', status='success',
                                        response_text='Unverified historical AI text')
        response = self.client.get('/analytics/')
        self.assertContains(response, 'không chứng minh dữ liệu đã có tại thời điểm lịch sử')
        self.assertContains(response, 'tạm ngưng')
        self.assertNotContains(response, 'Unverified historical AI text')
        self.assertNotContains(response, 'id="run-ai-analysis"')

    def test_intermarket_and_health_describe_missing_data(self):
        response = self.client.get('/intermarket/')
        self.assertContains(response, 'INSUFFICIENT_DATA')
        self.assertContains(response, 'Chưa có đủ cả hai loại chuỗi')
        response = self.client.get('/data-health/')
        self.assertContains(response, 'Chưa có nguồn dữ liệu được cấu hình')
