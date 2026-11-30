"""Previous-week levels derived explicitly from CFTC-published changes, not new observations."""
from datetime import date
from decimal import Decimal, InvalidOperation
from .cme_static import CME_STATIC_URL


def published_baseline(payload, *, report_type, market_code, report_date, trader_group):
    if not isinstance(payload, dict) or payload.get('endpoint') != CME_STATIC_URL or payload.get('scope') != 'futures_only' or report_type != 'legacy':
        return None
    row = payload.get('row', {})
    indices = {'noncommercial': (0, 1), 'commercial': (3, 4), 'nonreportable': (7, 8)}
    if trader_group not in indices or row.get('market_code') != market_code:
        return None
    try:
        current_date = date.fromisoformat(str(row['report_date']))
        previous_date = date.fromisoformat(str(row['previous_report_date']))
        if current_date != report_date or (current_date - previous_date).days != 7:
            return None
        long_index, short_index = indices[trader_group]
        changes = row['changes']
        long = Decimal(str(row[trader_group + '_long']))
        short = Decimal(str(row[trader_group + '_short']))
        old_long = long - Decimal(str(changes[long_index]))
        old_short = short - Decimal(str(changes[short_index]))
        old_oi = Decimal(str(row['open_interest'])) - Decimal(str(row['change_in_open_interest']))
        if not all(v.is_finite() and v >= 0 for v in (long, short, old_long, old_short, old_oi)):
            return None
        return dict(previous_date=previous_date, long=old_long, short=old_short,
                    net=old_long-old_short, oi=old_oi, current_long=long, current_short=short)
    except (KeyError, IndexError, TypeError, ValueError, InvalidOperation):
        return None
