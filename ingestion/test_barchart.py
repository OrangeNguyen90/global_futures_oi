from pathlib import Path
from tempfile import TemporaryDirectory
import pandas as pd
from django.test import TestCase
from django.utils import timezone
from cot.models import DataSource
from .models import Instrument, InstrumentSourceMapping, BarchartBar, CollectionJob
from .barchart import import_barchart, normalize_bar, ENDPOINT


class BarchartImportTests(TestCase):
    row = dict(symbol='TESTZ26', tradingDay='2026-01-06', open='10', high='12', low='9', close='11', volume='0', openInterest='100')

    def setUp(self):
        source = DataSource.objects.create(name='Barchart fixture', dataset_code='barchart-history', endpoint=ENDPOINT)
        instrument = Instrument.objects.create(market_id='fixture', name='Fixture contract', asset_class='test')
        self.mapping = InstrumentSourceMapping.objects.create(source=source, instrument=instrument,
            symbol='TESTZ26', verification_status='VERIFIED', verified_at=timezone.now(), evidence_url='https://example.invalid/fixture')

    def test_csv_and_xlsx_idempotency_revision_and_lineage(self):
        with TemporaryDirectory() as directory:
            for extension in ('csv', 'xlsx'):
                path = Path(directory) / f'fixture.{extension}'
                frame = pd.DataFrame([self.row])
                if extension == 'csv':
                    frame.to_csv(path, index=False)
                else:
                    frame.to_excel(path, index=False)
                job = import_barchart(path, license_reference='TEST ONLY', series_kind='contract')
                self.assertEqual(job.created, int(extension == 'csv'))
            self.assertEqual(BarchartBar.objects.get().volume, 0)
            self.assertIsNone(BarchartBar.objects.get().published_at)
            pd.DataFrame([dict(self.row, close='12')]).to_csv(path := Path(directory) / 'revised.csv', index=False)
            import_barchart(path, license_reference='TEST ONLY', series_kind='contract')
            self.assertEqual(BarchartBar.objects.count(), 2)

    def test_invalid_rows_and_unverified_mapping_roll_back(self):
        with self.assertRaises(ValueError):
            normalize_bar(dict(self.row, volume='1.5'))
        with self.assertRaises(ValueError):
            normalize_bar(dict(self.row, high='10'))
        self.mapping.verified_at = None
        self.mapping.save()
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'fixture.csv'
            pd.DataFrame([self.row]).to_csv(path, index=False)
            with self.assertRaises(ValueError):
                import_barchart(path, license_reference='TEST ONLY', series_kind='contract')
        self.assertEqual(BarchartBar.objects.count(), 0)
        self.assertEqual(CollectionJob.objects.get().status, 'failed')

    def test_mapping_status_is_required_even_with_timestamp_and_evidence(self):
        self.mapping.verification_status = 'UNVERIFIED'
        self.mapping.save()
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'fixture.csv'
            pd.DataFrame([self.row]).to_csv(path, index=False)
            with self.assertRaisesRegex(ValueError, 'verified mapping'):
                import_barchart(path, license_reference='TEST ONLY', series_kind='contract')
        self.assertFalse(BarchartBar.objects.exists())
