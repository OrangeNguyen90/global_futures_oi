from datetime import timedelta
from unittest.mock import Mock
from tempfile import TemporaryDirectory
from pathlib import Path
import csv
from django.test import TestCase
from django.utils import timezone
from .connectors import CFTCConnector, BarchartConnector, OANDAConnector
from .models import COTObservation, CollectionJob
from .service import collect, observations_as_of


class VersionedCollectionTests(TestCase):
    row = {'report_date_as_yyyy_mm_dd': '2026-01-06', 'cftc_contract_market_code': '001602',
           'market_and_exchange_names': 'WHEAT - CHICAGO BOARD OF TRADE',
           'open_interest_all': '100', 'comm_positions_long_all': '40', 'comm_positions_short_all': '50'}

    def connector(self, rows):
        connector = CFTCConnector()
        connector.fetch_historical = Mock(return_value=rows)
        return connector

    def test_idempotent_and_revisions_preserved(self):
        collect(connector=self.connector([self.row]))
        self.assertEqual(collect(connector=self.connector([self.row])).created, 0)
        collect(connector=self.connector([dict(self.row, open_interest_all='110')]))
        self.assertEqual(COTObservation.objects.count(), 2)
        self.assertEqual(COTObservation.objects.first().normalized['open_interest'], '100')
        self.assertIsNone(COTObservation.objects.first().publication_date)

    def test_invalid_batch_rolls_back_and_records_failure(self):
        with self.assertRaises(ValueError):
            collect(connector=self.connector([self.row, dict(self.row, open_interest_all='NaN')]))
        self.assertEqual(COTObservation.objects.count(), 0)
        self.assertEqual(CollectionJob.objects.get().status, 'failed')

    def test_no_backdated_availability(self):
        before = timezone.now() - timedelta(seconds=1)
        collect(connector=self.connector([self.row]))
        self.assertFalse(observations_as_of(before).exists())
        self.assertTrue(observations_as_of(timezone.now()).exists())

    def test_transport_and_pending_sources(self):
        session = Mock()
        session.get.return_value.json.return_value = [self.row]
        connector = CFTCConnector(session=session)
        self.assertEqual(connector.fetch_latest(limit=1), [self.row])
        self.assertIn('$order', session.get.call_args.kwargs['params'])
        for pending in (BarchartConnector(), OANDAConnector()):
            self.assertFalse(pending.validate_credentials())
            with self.assertRaises(RuntimeError):
                pending.fetch_latest()

    def test_csv_import_preserves_market_code_and_revision(self):
        from .file_import import import_file
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'official.csv'
            with path.open('w', newline='', encoding='utf-8') as handle:
                writer = csv.DictWriter(handle, fieldnames=list(self.row))
                writer.writeheader()
                writer.writerow(self.row)
            self.assertEqual(import_file(path, 'legacy').created, 1)
            self.assertEqual(import_file(path, 'legacy').created, 0)
            self.assertEqual(COTObservation.objects.get().market_code, '001602')

    def test_xlsx_import(self):
        import pandas as pd
        from .file_import import import_file
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'official.xlsx'
            pd.DataFrame([self.row]).to_excel(path, index=False, engine='openpyxl')
            job = import_file(path, 'legacy')
            self.assertEqual(job.created, 1)
            self.assertEqual(job.input_metadata['filename'], 'official.xlsx')
            self.assertEqual(len(job.input_metadata['sha256']), 64)
