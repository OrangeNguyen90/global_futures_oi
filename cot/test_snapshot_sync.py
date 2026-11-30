"""TEST DATA only; Django isolated test database."""
from pathlib import Path
from tempfile import TemporaryDirectory
from django.test import TestCase
from .test_crawl import PAYLOAD
from .models import COTReport, COTPosition
from .snapshot_sync import sync_snapshots


class SnapshotSyncTests(TestCase):
    def test_published_weekly_changes_without_creating_previous_report(self):
        from .analytics import position_dataframe
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'test.htm'
            path.write_bytes(PAYLOAD.replace(b'NUMBER OF TRADERS',
                b'CHANGES FROM 01/20/26 (CHANGE IN OPEN INTEREST: 10)\n5 -5 0 0 0 0 0 0 0\nNUMBER OF TRADERS'))
            sync_snapshots([path])
            row = position_dataframe().query('trader_group == "noncommercial"').iloc[0]
            self.assertEqual(row.previous_report_date, '2026-01-20')
            self.assertEqual(row.long_delta, 5)
            self.assertEqual(row.short_delta, -5)
            self.assertTrue(row.long_major)
            self.assertEqual(row.long_relative, 100)
            self.assertEqual(COTReport.objects.count(), 1)
            response = self.client.get('/')
            self.assertContains(response, 'CHANGES FROM')
            self.assertContains(response, '2026-01-20')

    def test_import_idempotent_dashboard_and_revision_protection(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'test.htm'
            path.write_bytes(PAYLOAD)
            self.assertEqual(sync_snapshots([path]).records_created, 1)
            self.assertEqual(sync_snapshots([path]).records_created, 0)
            self.assertEqual(COTReport.objects.count(), 1)
            self.assertEqual(COTPosition.objects.count(), 3)
            response = self.client.get('/')
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.context['records'][0]['report_date'], '2026-01-27')
            path.write_bytes(PAYLOAD.replace(b'INTEREST: 100', b'INTEREST: 110'))
            with self.assertRaisesRegex(ValueError, 'Revision conflict'):
                sync_snapshots([path])
            self.assertEqual(COTReport.objects.get().open_interest, 100)
