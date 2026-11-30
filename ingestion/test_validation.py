import pandas as pd
from django.test import SimpleTestCase

from .validation import validate_market_frame


class MarketFrameValidationTests(SimpleTestCase):
    def test_ohlc_requires_all_columns(self):
        frame = pd.DataFrame([{'observation_date': '2026-01-01', 'open': 1, 'high': 2, 'close': 1}])
        self.assertIn('MISSING_OHLC_COLUMNS', {item['code'] for item in validate_market_frame(frame, ohlc=True)})

    def test_ohlc_rejects_missing_non_numeric_infinite_and_inverted_values(self):
        frame = pd.DataFrame([
            {'open': 1, 'high': 2, 'low': None, 'close': 1},
            {'open': 'bad', 'high': 2, 'low': 0, 'close': 1},
            {'open': 1, 'high': float('inf'), 'low': 0, 'close': 1},
            {'open': 1, 'high': 0, 'low': 2, 'close': 1},
            {'open': -1, 'high': 2, 'low': -2, 'close': 1},
        ])
        invalid = [item['row'] for item in validate_market_frame(frame, ohlc=True) if item['code'] == 'INVALID_OHLC']
        self.assertEqual(invalid, [0, 1, 2, 3])

    def test_duplicates_default_to_whole_row_not_just_date(self):
        frame = pd.DataFrame([
            {'observation_date': '2026-01-01', 'symbol': 'A', 'close': 1},
            {'observation_date': '2026-01-01', 'symbol': 'B', 'close': 1},
            {'observation_date': '2026-01-01', 'symbol': 'A', 'close': 1},
        ])
        duplicates = [item['row'] for item in validate_market_frame(frame) if item['code'] == 'DUPLICATE_RECORD']
        self.assertEqual(duplicates, [2])

    def test_duplicate_columns_reported_without_attempting_validation(self):
        frame = pd.DataFrame([['2026-01-01', '2026-01-02']], columns=['observation_date', 'observation_date'])
        self.assertEqual(validate_market_frame(frame)[0]['code'], 'DUPLICATE_COLUMNS')
