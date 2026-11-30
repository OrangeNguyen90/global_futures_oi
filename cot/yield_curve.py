"""Descriptive curve spreads from stored, available Treasury observations."""
from datetime import date
from decimal import Decimal

import pandas as pd
from django.db.models import Q
from django.utils import timezone

from ingestion.models import TreasuryYieldObservation
from ingestion.treasury import DATASET
from .models import DataSource
from .intermarket import _cutoff


# All four inputs are par yields in percent per annum from the same source.
PAIRS = {
    '10y_2y': ('BC_2YEAR', 'BC_10YEAR'),
    '10y_3m': ('BC_3MONTH', 'BC_10YEAR'),
    '30y_10y': ('BC_10YEAR', 'BC_30YEAR'),
}
FLAT_THRESHOLD_PP = Decimal('0.10')  # Display convention, not a trading rule.


def _missing(reason):
    return {'status': 'INSUFFICIENT_DATA', 'reason': reason}


def curve_snapshot(*, as_of: date | None = None, source_id: int | None = None):
    cutoff = _cutoff(as_of)
    rows = TreasuryYieldObservation.objects.filter(
        validation_status='VALIDATED', validated_at__isnull=False, validated_at__lte=cutoff,
        collected_at__lte=cutoff, observation_date__lte=timezone.localtime(cutoff).date(),
    ).filter(Q(publication_timestamp__isnull=True) | Q(publication_timestamp__lte=cutoff)).values(
        'id', 'source_id', 'series_code', 'observation_date', 'value', 'revision', 'collected_at',
        'publication_timestamp', 'validated_at')
    frame = pd.DataFrame.from_records(rows).rename(columns={'series_code': 'series'})
    if not frame.empty:
        source_ids = set(frame['source_id'].tolist())
        compatible = [source.pk for source in DataSource.objects.filter(pk__in=source_ids)
                      if isinstance(source.metadata, dict)
                      and source.metadata.get('dataset') == DATASET
                      and source.metadata.get('units') == 'percent per annum']
        frame = frame[frame['source_id'].isin(compatible)]
        frame = frame.sort_values(['revision', 'collected_at', 'id']).drop_duplicates(
            ['source_id', 'series', 'observation_date'], keep='last')
    result = {'as_of': as_of.isoformat() if as_of else None,
              'calculated_at': timezone.now().isoformat(), 'source_id': source_id,
              'unit': 'percentage points', 'flat_threshold_pp': str(FLAT_THRESHOLD_PP),
              'limitations': ['When publication time is unknown, first collection is a conservative availability bound, not a publication time.',
                              'Validation is a recorded structural check; revisions before first collection are unavailable.',
                              'Spread changes are descriptive and do not establish causes or returns.'],
              'spreads': {}}
    for name, (short, long) in PAIRS.items():
        if frame.empty:
            result['spreads'][name] = _missing('No compatible observations validated and collected by the cutoff')
            continue
        subset = frame[frame['series'].isin([short, long])]
        if source_id is not None:
            subset = subset[subset['source_id'] == source_id]
        sources = subset['source_id'].unique()
        if len(sources) != 1:
            result['spreads'][name] = _missing('Select one source or provide both tenors from a single source')
            continue
        left = subset[subset['series'] == short]
        right = subset[subset['series'] == long]
        aligned = left.merge(right, on='observation_date', suffixes=('_short', '_long'), validate='one_to_one').sort_values('observation_date')
        if aligned.empty:
            result['spreads'][name] = _missing('No aligned dates for both tenors')
            continue
        current = aligned.iloc[-1]
        short_value, long_value = Decimal(str(current['value_short'])), Decimal(str(current['value_long']))
        if not short_value.is_finite() or not long_value.is_finite():
            result['spreads'][name] = _missing('Non-finite yield')
            continue
        spread = long_value - short_value
        shape = 'INVERTED' if spread < 0 else ('FLAT' if spread <= FLAT_THRESHOLD_PP else 'NORMAL')
        item = {'status': 'OK', 'source_id': int(sources[0]), 'short_series': short, 'long_series': long,
                'date': current['observation_date'].isoformat(), 'short_yield_pct': str(short_value),
                'long_yield_pct': str(long_value), 'spread_pp': str(spread), 'shape': shape,
                'observation_ids': [int(current['id_short']), int(current['id_long'])],
                'publication_times': [value.isoformat() if pd.notna(value) else None
                                      for value in (current['publication_timestamp_short'], current['publication_timestamp_long'])],
                'collection_times': [value.isoformat() for value in (current['collected_at_short'], current['collected_at_long'])],
                'validation_times': [value.isoformat() for value in (current['validated_at_short'], current['validated_at_long'])],
                'movement': 'INSUFFICIENT_DATA', 'previous_date': None}
        if len(aligned) >= 2:
            previous = aligned.iloc[-2]
            prev_short, prev_long = Decimal(str(previous['value_short'])), Decimal(str(previous['value_long']))
            if prev_short.is_finite() and prev_long.is_finite():
                ds, dl = short_value - prev_short, long_value - prev_long
                slope_change = dl - ds
                if slope_change == 0:
                    movement = 'UNCHANGED_SLOPE'
                elif ds >= 0 and dl >= 0:
                    movement = 'BEAR_STEEPENING' if slope_change > 0 else 'BEAR_FLATTENING'
                elif ds <= 0 and dl <= 0:
                    movement = 'BULL_STEEPENING' if slope_change > 0 else 'BULL_FLATTENING'
                else:
                    movement = 'MIXED_STEEPENING' if slope_change > 0 else 'MIXED_FLATTENING'
                item.update(previous_date=previous['observation_date'].isoformat(), movement=movement,
                            short_change_pp=str(ds), long_change_pp=str(dl),
                            spread_change_pp=str(slope_change),
                            previous_observation_ids=[int(previous['id_short']), int(previous['id_long'])])
        result['spreads'][name] = item
    return result
