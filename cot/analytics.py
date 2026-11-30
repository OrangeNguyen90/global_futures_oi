from __future__ import annotations

from decimal import Decimal
from typing import Any

import pandas as pd
from django.db.models import QuerySet

from .models import COTPosition, COTReport


OI_ROLLING_WINDOW = 8
OI_ZSCORE_WINDOW = 26
OI_ANOMALY_THRESHOLD = 2.5
MAJOR_OI_CHANGE_PCT = 10
MAJOR_COT_CHANGE_PCT = 10
MAJOR_NET_OI_CHANGE_PP = 5


def cot_change(current, previous, *, net=False, previous_oi=None):
    """Long/Short: 10%; signed Net: delta / previous OI >= 5 percentage points."""
    if any(value is None or pd.isna(value) for value in (current, previous)):
        return {'delta': None, 'relative': None, 'major': False}
    delta = current - previous
    denominator = previous_oi if net else previous
    relative = (delta / denominator * 100 if denominator is not None
                and not pd.isna(denominator) and denominator > 0 else None)
    threshold = MAJOR_NET_OI_CHANGE_PP if net else MAJOR_COT_CHANGE_PCT
    return {'delta': delta, 'relative': relative,
            'major': relative is not None and abs(relative) >= threshold}


def is_major_oi_change(value: Any) -> bool:
    """Flag a verified OI percentage change of at least ten percent in either direction."""
    return value is not None and not pd.isna(value) and abs(value) >= MAJOR_OI_CHANGE_PCT


def _empty_report_frame() -> pd.DataFrame:
    return pd.DataFrame(columns=["id", "source_id", "report_type", "report_date", "market_code", "market_name", "asset_group", "open_interest", "change_in_open_interest", "oi_change", "oi_change_pct", "oi_rolling_mean", "oi_zscore", "oi_anomaly", "report_gap_days"])


def calculate_oi_indicators(frame: pd.DataFrame, *, rolling_window: int = OI_ROLLING_WINDOW, zscore_window: int = OI_ZSCORE_WINDOW, anomaly_threshold: float = OI_ANOMALY_THRESHOLD) -> pd.DataFrame:
    """Calculate OI metrics without filling missing observations or mixing report types."""
    if frame.empty:
        return _empty_report_frame()
    result = frame.copy()
    result["report_date"] = pd.to_datetime(result["report_date"], errors="coerce")
    result["open_interest"] = pd.to_numeric(result["open_interest"], errors="coerce")
    result = result.dropna(subset=["report_date"]).sort_values(["source_id", "report_type", "market_code", "report_date"]).reset_index(drop=True)
    group = result.groupby(["source_id", "report_type", "market_code"], dropna=False, sort=False)
    previous_date = group["report_date"].shift(1)
    previous_oi = group["open_interest"].shift(1)
    result["report_gap_days"] = (result["report_date"] - previous_date).dt.days
    result["oi_change"] = result["open_interest"] - previous_oi
    result["oi_change_pct"] = (result["oi_change"] / previous_oi.where(previous_oi.ne(0)) * 100).round(4)
    result["oi_rolling_mean"] = group["open_interest"].transform(lambda values: values.rolling(rolling_window, min_periods=3).mean()).round(4)
    rolling_mean = group["open_interest"].transform(lambda values: values.rolling(zscore_window, min_periods=8).mean())
    rolling_std = group["open_interest"].transform(lambda values: values.rolling(zscore_window, min_periods=8).std(ddof=0))
    result["oi_zscore"] = ((result["open_interest"] - rolling_mean) / rolling_std.where(rolling_std.ne(0))).round(4)
    result["oi_anomaly"] = result["oi_zscore"].abs().ge(anomaly_threshold).fillna(False)
    return result


def report_dataframe(reports: QuerySet[COTReport] | None = None) -> pd.DataFrame:
    reports = reports if reports is not None else COTReport.objects.all()
    rows = list(reports.values("id", "source_id", "source__name", "report_type", "report_date", "publication_date", "market_code", "market_name", "asset_group", "open_interest", "change_in_open_interest"))
    if not rows:
        return _empty_report_frame()
    return calculate_oi_indicators(pd.DataFrame(rows))


def position_dataframe(reports: QuerySet[COTReport] | None = None) -> pd.DataFrame:
    report_ids = reports.values_list("id", flat=True) if reports is not None else COTReport.objects.values_list("id", flat=True)
    rows = list(COTPosition.objects.filter(report_id__in=report_ids).values("report_id", "trader_group", "long_position", "short_position", "report__source_id", "report__report_type", "report__report_date", "report__market_code", "report__market_name", "report__open_interest"))
    columns = ["report_id", "trader_group", "long_position", "short_position", "net_position", "net_oi_ratio", "net_position_change", "report_date", "market_code", "market_name", "report_type", "source_id", "open_interest"]
    if not rows:
        return pd.DataFrame(columns=columns)
    frame = pd.DataFrame(rows).rename(columns={"report__source_id": "source_id", "report__report_type": "report_type", "report__report_date": "report_date", "report__market_code": "market_code", "report__market_name": "market_name", "report__open_interest": "open_interest"})
    for column in ("long_position", "short_position", "open_interest"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame["report_date"] = pd.to_datetime(frame["report_date"], errors="coerce")
    frame["net_position"] = frame["long_position"] - frame["short_position"]
    frame["net_oi_ratio"] = (frame["net_position"] / frame["open_interest"].where(frame["open_interest"].ne(0)) * 100).round(4)
    frame = frame.sort_values(["source_id", "report_type", "market_code", "trader_group", "report_date"])
    group = frame.groupby(["source_id", "report_type", "market_code", "trader_group"], dropna=False, sort=False)
    frame["net_position_change"] = (frame["net_position"] - group["net_position"].shift(1)).round(4)
    previous_date = group['report_date'].shift(1)
    frame['previous_report_date'] = previous_date.dt.strftime('%Y-%m-%d')
    gap = (frame['report_date'] - previous_date).dt.days
    previous_oi = group['open_interest'].shift(1)
    for field, prefix in (('long_position', 'long'), ('short_position', 'short'), ('net_position', 'net')):
        previous = group[field].shift(1).where(gap.between(1, 14))
        changes = [cot_change(now, old, net=prefix == 'net', previous_oi=oi)
                   for now, old, oi in zip(frame[field], previous, previous_oi)]
        for key in ('delta', 'relative', 'major'):
            frame[f'{prefix}_{key}'] = [change[key] for change in changes]
    # When a previous stored observation is absent, use the published weekly
    # changes from this exact Legacy snapshot, clearly labelled as derived.
    from .published_changes import published_baseline
    payloads = dict(COTReport.objects.filter(pk__in=frame['report_id'].tolist()).values_list('pk', 'raw_payload'))
    frame['comparison_basis'] = 'Báo cáo đã lưu'
    for index, row in frame.iterrows():
        baseline = published_baseline(payloads.get(row['report_id']), report_type=row['report_type'],
            market_code=row['market_code'], report_date=row['report_date'].date(), trader_group=row['trader_group'])
        if baseline is None or float(baseline['current_long']) != row['long_position'] or float(baseline['current_short']) != row['short_position']:
            continue
        if not pd.isna(row['previous_report_date']) and row['previous_report_date'] >= baseline['previous_date'].isoformat():
            continue
        frame.at[index, 'previous_report_date'] = baseline['previous_date'].isoformat()
        frame.at[index, 'comparison_basis'] = 'CHANGES FROM của CFTC; kỳ trước suy ra từ chênh lệch công bố'
        for prefix, field in (('long', 'long_position'), ('short', 'short_position'), ('net', 'net_position')):
            change = cot_change(row[field], float(baseline[prefix]), net=prefix == 'net', previous_oi=float(baseline['oi']))
            for key, value in change.items():
                frame.at[index, f'{prefix}_{key}'] = value
        frame.at[index, 'net_position_change'] = frame.at[index, 'net_delta']
    return frame


def _latest_per_market(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.empty:
        return frame
    return frame.sort_values("report_date").groupby(["source_id", "report_type", "market_code"], as_index=False, dropna=False).tail(1)


def chart_history(frame: pd.DataFrame, *, limit=6) -> list[dict[str, Any]]:
    """Bound chart payloads to the largest latest OI series, preserving identity."""
    if frame.empty:
        return []
    keys = ['source_id', 'report_type', 'market_code']
    latest = _latest_per_market(frame).dropna(subset=['open_interest']).nlargest(limit, 'open_interest')
    selected = pd.MultiIndex.from_frame(latest[keys])
    mask = pd.MultiIndex.from_frame(frame[keys]).isin(selected)
    return frame[mask].sort_values('report_date')[
        ['report_date', 'open_interest', 'market_name', *keys]
    ].dropna(subset=['open_interest']).assign(report_date=lambda values: values['report_date'].dt.strftime('%Y-%m-%d')).to_dict('records')


def oi_ranking(reports: QuerySet[COTReport] | None = None, *, ascending: bool = False, limit: int = 20, frame=None) -> list[dict[str, Any]]:
    frame = _latest_per_market(frame if frame is not None else report_dataframe(reports)).dropna(subset=["oi_change_pct"])
    frame = frame[frame["oi_change_pct"].lt(0) if ascending else frame["oi_change_pct"].gt(0)]
    if frame.empty:
        return []
    result = frame.sort_values("oi_change_pct", ascending=ascending).head(limit)
    records = result[["market_name", "market_code", "source_id", "report_type", "report_date", "open_interest", "oi_change", "oi_change_pct", "oi_zscore", "oi_anomaly"]].assign(report_date=lambda x: x["report_date"].dt.date.astype(str), major_oi_change=lambda x: x["oi_change_pct"].abs().ge(MAJOR_OI_CHANGE_PCT)).to_dict("records")
    for record in records:
        if pd.isna(record["oi_zscore"]):
            record["oi_zscore"] = None
    return records


def position_ranking(reports: QuerySet[COTReport] | None = None, *, ascending: bool = False, limit: int = 20, frame=None) -> list[dict[str, Any]]:
    frame = frame if frame is not None else position_dataframe(reports)
    if frame.empty:
        return []
    latest = frame.sort_values("report_date").groupby(["source_id", "report_type", "market_code", "trader_group"], as_index=False, dropna=False).tail(1)
    result = latest.sort_values("net_position_change", ascending=ascending, na_position="last").head(limit)
    return result[["market_name", "market_code", "source_id", "report_type", "trader_group", "report_date", "net_position", "net_oi_ratio", "net_position_change"]].assign(report_date=lambda x: x["report_date"].dt.date.astype(str)).to_dict("records")


def analytics_snapshot(reports: QuerySet[COTReport] | None = None, *, market_code: str = "", report_frame=None, position_frame=None) -> dict[str, Any]:
    report_frame = report_frame if report_frame is not None else report_dataframe(reports)
    position_frame = position_frame if position_frame is not None else position_dataframe(reports)
    if market_code:
        report_frame = report_frame[report_frame["market_code"] == market_code]
        position_frame = position_frame[position_frame["market_code"] == market_code]
    latest_reports = _latest_per_market(report_frame)
    latest_positions = position_frame.sort_values("report_date").groupby(["source_id", "report_type", "market_code", "trader_group"], dropna=False).tail(1) if not position_frame.empty else position_frame

    def clean(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
        def json_value(value: Any) -> Any:
            if value is None or (not isinstance(value, (list, dict)) and pd.isna(value)):
                return None
            if isinstance(value, Decimal):
                return float(value)
            return value.isoformat() if hasattr(value, "isoformat") else value
        return [{key: json_value(value) for key, value in record.items()} for record in records]

    return {"as_of_report_date": latest_reports["report_date"].max().date().isoformat() if not latest_reports.empty else None, "report_ids": [int(value) for value in latest_reports["id"].dropna().tolist()] if "id" in latest_reports else [], "reports": clean(latest_reports.to_dict("records")), "positions": clean(latest_positions.to_dict("records")), "oi_anomalies": clean(report_frame[report_frame["oi_anomaly"]].tail(20).to_dict("records"))}
