"""Deterministic validation helpers for stored market-data payloads."""
from __future__ import annotations

import numpy as np
import pandas as pd


def validate_market_frame(frame: pd.DataFrame, *, date_column='observation_date', ohlc=False) -> list[dict]:
    """Validate rows; exact duplicates are detected without guessing a market's key."""
    errors: list[dict] = []
    if frame.columns.duplicated().any():
        errors.append({'code': 'DUPLICATE_COLUMNS', 'message': 'Input has duplicate columns'})
        return errors
    for index in frame.index[frame.duplicated(keep='first')]:
        errors.append({'code': 'DUPLICATE_RECORD', 'row': int(index), 'message': 'Exact duplicate record'})
    if date_column in frame:
        parsed = pd.to_datetime(frame[date_column], errors='coerce', utc=True)
        for index in frame.index[parsed.isna()]:
            errors.append({'code': 'INVALID_DATE', 'row': int(index), 'message': 'Invalid observation timestamp/date'})
    if ohlc:
        columns = ['open', 'high', 'low', 'close']
        missing = [column for column in columns if column not in frame.columns]
        if missing:
            errors.append({'code': 'MISSING_OHLC_COLUMNS', 'message': 'Missing OHLC columns: ' + ', '.join(missing)})
        else:
            numeric = frame[columns].apply(pd.to_numeric, errors='coerce')
            bad = (~np.isfinite(numeric)).any(axis=1)
            bad |= (numeric['high'] < numeric[['open', 'low', 'close']].max(axis=1))
            bad |= (numeric['low'] > numeric[['open', 'high', 'close']].min(axis=1))
            for index in frame.index[bad]:
                errors.append({'code': 'INVALID_OHLC', 'row': int(index), 'message': 'OHLC values or relationship are invalid'})
    for column in ('volume', 'open_interest'):
        if column in frame:
            values = pd.to_numeric(frame[column], errors='coerce')
            for index in frame.index[values.lt(0).fillna(False)]:
                errors.append({'code': 'NEGATIVE_VALUE', 'row': int(index), 'message': f'{column} cannot be negative'})
    return errors

