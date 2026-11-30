"""TEST DATA only; no production database or external HTTP requests."""
from datetime import date
from decimal import Decimal
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from django.core.management import call_command
from django.test import SimpleTestCase

from cot.management.commands.crawl_cftc import comparisons, validated_rows


PAYLOAD = b'''TEST DATA Code-001
FUTURES ONLY POSITIONS AS OF 01/27/26
OPEN INTEREST: 100
COMMITMENTS
10 20 0 30 40 40 60 60 40
NUMBER OF TRADERS
1 1 1 1 1 1 1
'''


class CrawlTests(SimpleTestCase):
    def test_calendar_alignment_missing_stale_zero_and_market_isolation(self):
        def row(value):
            return {'market_name': 'TEST DATA', 'open_interest': Decimal(value)}
        history = {('001', date(2026, 2, 17)): row(150),
                   ('001', date(2026, 1, 27)): row(100),
                   ('001', date(2026, 1, 6)): row(0),
                   ('002', date(2026, 2, 17)): row(999)}
        results = [r for r in comparisons(history) if r['metric'] == 'open_interest']
        self.assertEqual(results[0]['delta'], 50)
        self.assertEqual(results[0]['lag_days'], 1)
        self.assertIsNone(results[1]['percent'])
        self.assertEqual(results[2]['status'], 'missing')
        del history[('001', date(2026, 1, 27))]
        self.assertEqual(comparisons(history)[0]['status'], 'stale')

    def test_repeated_download_and_revision(self):
        with TemporaryDirectory() as directory:
            response = Mock(content=PAYLOAD, headers={})
            with patch('cot.management.commands.crawl_cftc.requests.get', return_value=response):
                for _ in range(2):
                    call_command('crawl_cftc', output_dir=Path(directory), stdout=StringIO())
                self.assertEqual(len(list(Path(directory).glob('*.htm'))), 1)
                response.content = PAYLOAD + b'<!-- dynamic page token -->'
                call_command('crawl_cftc', output_dir=Path(directory), stdout=StringIO())
                self.assertEqual(len(list(Path(directory).glob('*.htm'))), 1)
                response.content = PAYLOAD.replace(b'INTEREST: 100', b'INTEREST: 110')
                call_command('crawl_cftc', output_dir=Path(directory), stdout=StringIO())
                self.assertEqual(len(list(Path(directory).glob('*.htm'))), 2)
            self.assertFalse((Path(directory) / '.crawl_cftc.lock').exists())

    def test_block_page_and_partial_report_rejected(self):
        for payload in (b'<html>Access denied</html>', PAYLOAD + b'BROKEN Code-002\n'):
            with self.assertRaises(ValueError):
                validated_rows(payload)
