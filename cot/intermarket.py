from __future__ import annotations

from datetime import date, datetime, time
import math
from typing import Any

import pandas as pd
from django.utils import timezone

from ingestion.models import FuturesPrice, TreasuryYieldObservation


MIN_SAMPLES = 20


def _insufficient(reason: str, *, samples: int = 0) -> dict[str, Any]:
    return {
        'status': 'INSUFFICIENT_DATA',
        'reason': reason,
        'samples': samples,
        'minimum_samples': MIN_SAMPLES,
        'value': None,
    }


def _cutoff(as_of: date | None) -> datetime:
    """A date means the end of that local date, never later than now."""
    now = timezone.now()
    if as_of is None:
        return now
    end = timezone.make_aware(datetime.combine(as_of, time.max), timezone.get_current_timezone())
    return min(end, now)


def _price_series(*, as_of: date | None = None) -> pd.DataFrame:
    cutoff = _cutoff(as_of)
    rows = FuturesPrice.objects.filter(
        close__isnull=False, validation_status='VALIDATED',
        contract__validation_status='VALIDATED',
        observation_date__lte=timezone.localtime(cutoff).date(),
        publication_timestamp__isnull=False, publication_timestamp__lte=cutoff,
        collected_at__lte=cutoff,
    ).values('contract_id', 'contract__instrument__market_id', 'observation_date', 'close', 'revision', 'collected_at', 'id')
    frame = pd.DataFrame.from_records(rows).rename(columns={'contract__instrument__market_id': 'series'})
    if not frame.empty:
        frame = frame.sort_values(['revision', 'collected_at', 'id']).drop_duplicates(['contract_id', 'observation_date'], keep='last')
    return frame


def _yield_series(*, as_of: date | None = None) -> pd.DataFrame:
    cutoff = _cutoff(as_of)
    rows = TreasuryYieldObservation.objects.filter(
        validation_status='VALIDATED', observation_date__lte=timezone.localtime(cutoff).date(),
        validated_at__isnull=False, validated_at__lte=cutoff,
        publication_timestamp__isnull=False, publication_timestamp__lte=cutoff,
        collected_at__lte=cutoff,
    ).values('source_id', 'series_code', 'observation_date', 'value', 'revision', 'collected_at', 'id')
    frame = pd.DataFrame.from_records(rows).rename(columns={'series_code': 'series'})
    if not frame.empty:
        frame = frame.sort_values(['revision', 'collected_at', 'id']).drop_duplicates(['source_id', 'series', 'observation_date'], keep='last')
    return frame


def correlation(*, left_series: str, right_series: str, as_of: date | None = None) -> dict[str, Any]:
    prices = _price_series(as_of=as_of)
    yields = _yield_series(as_of=as_of)
    left = prices[prices['series'] == left_series] if not prices.empty else pd.DataFrame()
    right = yields[yields['series'] == right_series] if not yields.empty else pd.DataFrame()
    if left.empty or right.empty:
        return _insufficient('one or both validated and available series are missing')
    if left['contract_id'].nunique() != 1:
        return _insufficient('multiple contracts for this market; select a verified single contract series')
    if right['source_id'].nunique() != 1:
        return _insufficient('multiple sources for this yield series; source selection is required')
    aligned = left[['observation_date', 'close']].merge(
        right[['observation_date', 'value']], on='observation_date', how='inner', validate='one_to_one'
    ).sort_values('observation_date')
    price = pd.to_numeric(aligned['close'], errors='coerce')
    yield_value = pd.to_numeric(aligned['value'], errors='coerce')
    if not all(math.isfinite(float(value)) and value > 0 for value in price):
        return _insufficient('non-positive or non-finite futures price cannot be used for percentage returns')
    changes = pd.DataFrame({'price_return': price.pct_change(fill_method=None), 'yield_change': yield_value.diff()}).dropna()
    changes = changes[changes.map(lambda value: math.isfinite(float(value))).all(axis=1)]
    samples = len(changes)
    if samples < MIN_SAMPLES:
        return _insufficient('aligned change observations below minimum', samples=samples)
    if changes['price_return'].nunique() < 2 or changes['yield_change'].nunique() < 2:
        return _insufficient('correlation is undefined for a constant series', samples=samples)
    value = float(changes['price_return'].corr(changes['yield_change']))
    if not math.isfinite(value):
        return _insufficient('correlation is undefined', samples=samples)
    return {
        'status': 'OK', 'reason': '', 'samples': samples, 'minimum_samples': MIN_SAMPLES,
        'value': round(value, 8), 'method': 'pearson_price_return_vs_yield_change',
        'contract_id': int(left['contract_id'].iloc[0]), 'yield_source_id': int(right['source_id'].iloc[0]),
    }


def snapshot(*, left_series: str = '', right_series: str = '', as_of: date | None = None) -> dict[str, Any]:
    return {
        'as_of': as_of.isoformat() if as_of else None,
        'left_series': left_series,
        'right_series': right_series,
        'correlation': correlation(left_series=left_series, right_series=right_series, as_of=as_of) if left_series and right_series else _insufficient('series parameters are required'),
        'available_price_series': sorted(set(_price_series(as_of=as_of).get('series', pd.Series(dtype=str)).dropna().tolist())),
        'available_yield_series': sorted(set(_yield_series(as_of=as_of).get('series', pd.Series(dtype=str)).dropna().tolist())),
    }


def rolling_correlation(*, left_series: str, right_series: str, window: int = 21,
                        method: str = 'pearson', as_of: date | None = None) -> dict[str, Any]:
    """Trailing correlation on aligned price returns and yield changes.

    Each window uses only observations up to its endpoint among data available
    at the query cutoff. Historical validation timestamps are not yet tracked
    for the existing futures series, so this is not a point-in-time backtest.
    """
    if method not in ('pearson', 'spearman') or not 20 <= window <= 2520:
        raise ValueError('method must be pearson or spearman; window must be between 20 and 2520')
    prices, yields = _price_series(as_of=as_of), _yield_series(as_of=as_of)
    left = prices[prices['series'] == left_series] if not prices.empty else pd.DataFrame()
    right = yields[yields['series'] == right_series] if not yields.empty else pd.DataFrame()
    base = {'left_series': left_series, 'right_series': right_series, 'as_of': as_of.isoformat() if as_of else None,
            'method': method, 'window': window, 'calculated_at': timezone.now().isoformat(),
            'uncertainty': 'Confidence intervals not estimated; serial dependence and sample selection are not modeled.',
            'limitations': ['Validation status at historical dates is unavailable.',
                            'Aligned returns can span multiple sessions when dates are missing; no observations are filled.',
                            'Correlation does not establish causation.'], 'points': []}
    if left.empty or right.empty:
        return dict(base, status='INSUFFICIENT_DATA', reason='one or both validated and available series are missing', samples=0)
    if left['contract_id'].nunique() != 1 or right['source_id'].nunique() != 1:
        return dict(base, status='INSUFFICIENT_DATA', reason='multiple contracts or yield sources cannot be combined', samples=0)
    aligned = left[['observation_date', 'close']].merge(
        right[['observation_date', 'value']], on='observation_date', how='inner', validate='one_to_one'
    ).sort_values('observation_date')
    price = pd.to_numeric(aligned['close'], errors='coerce')
    values = pd.to_numeric(aligned['value'], errors='coerce')
    if not all(math.isfinite(float(value)) and value > 0 for value in price):
        return dict(base, status='INSUFFICIENT_DATA', reason='price returns require finite, positive prices', samples=0)
    changes = pd.DataFrame({'date': aligned['observation_date'], 'price': price.pct_change(fill_method=None),
                            'yield': values.diff()}).dropna()
    changes = changes[changes[['price', 'yield']].map(lambda value: math.isfinite(float(value))).all(axis=1)]
    base.update(contract_id=int(left['contract_id'].iloc[0]), yield_source_id=int(right['source_id'].iloc[0]),
                aligned_observations=len(aligned),
                coverage_start=aligned['observation_date'].iloc[0].isoformat() if not aligned.empty else None,
                coverage_end=aligned['observation_date'].iloc[-1].isoformat() if not aligned.empty else None)
    if len(changes) < window:
        return dict(base, status='INSUFFICIENT_DATA', reason='aligned changes below requested window', samples=len(changes))
    for end in range(window, len(changes) + 1):
        sample = changes.iloc[end - window:end]
        x, y = sample['price'], sample['yield']
        if x.nunique() < 2 or y.nunique() < 2:
            value = None
        else:
            if method == 'spearman':
                x, y = x.rank(method='average'), y.rank(method='average')
            coefficient = float(x.corr(y))
            value = round(coefficient, 8) if math.isfinite(coefficient) else None
        base['points'].append({'date': sample['date'].iloc[-1].isoformat(), 'samples': len(sample), 'value': value})
    if base['points'][-1]['value'] is None:
        return dict(base, status='INSUFFICIENT_DATA', reason='latest window has undefined correlation', samples=window)
    return dict(base, status='OK', reason='', samples=window)
