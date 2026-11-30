from pathlib import Path
from tempfile import TemporaryDirectory
import zipfile

import pandas as pd
from django.test import TestCase, Client
from django.utils import timezone

from cot.models import DataSource
from .file_import import read_import_preview, safe_archive_members
from .models import Instrument, InstrumentSourceMapping
from .validation import validate_market_frame


class Phase2InfrastructureTests(TestCase):
    def setUp(self):
        self.source = DataSource.objects.create(name='TEST DATA source', dataset_code='test-phase2', endpoint='https://example.invalid', is_enabled=True)
        self.instrument = Instrument.objects.create(market_id='TEST-DATA-001', name='TEST DATA', asset_class='test')

    def test_mapping_defaults_unverified_and_verified_requires_evidence(self):
        mapping = InstrumentSourceMapping.objects.create(source=self.source, instrument=self.instrument, symbol='TEST')
        self.assertFalse(mapping.is_verified)
        mapping.verified_at = timezone.now()
        mapping.evidence_url = 'https://example.invalid/test'
        mapping.verification_status = 'VERIFIED'
        mapping.save()
        self.assertTrue(mapping.is_verified)

    def test_zip_preview_rejects_path_traversal(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'fixture.zip'
            with zipfile.ZipFile(path, 'w') as archive:
                archive.writestr('../escape.csv', 'observation_date,close\n2026-01-01,1\n')
            with self.assertRaises(ValueError):
                safe_archive_members(path)

    def test_zip_preview_accepts_supported_file(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'fixture.zip'
            with zipfile.ZipFile(path, 'w') as archive:
                archive.writestr('data.csv', 'observation_date,open,high,low,close\n2026-01-01,1,2,0,1.5\n')
            frame = read_import_preview(path)
            self.assertEqual(frame.iloc[0]['close'], '1.5')

    def test_validation_flags_bad_ohlc_and_negative_oi(self):
        frame = pd.DataFrame([{'observation_date': 'bad', 'open': 2, 'high': 1, 'low': 0, 'close': 2, 'open_interest': -1}])
        codes = {item['code'] for item in validate_market_frame(frame, ohlc=True)}
        self.assertEqual(codes, {'INVALID_DATE', 'INVALID_OHLC', 'NEGATIVE_VALUE'})

    def test_data_health_endpoint_is_database_backed(self):
        response = Client().get('/data-health/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'TEST DATA source')

