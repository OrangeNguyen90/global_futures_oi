"""Download and parse the CFTC CME Futures Only fixed-width report."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

import requests
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import COTPosition, COTReport, DataSource, SyncRun

CME_STATIC_URL = "https://www.cftc.gov/dea/futures/deacmesf.htm"
NUMBER_RE = re.compile(r"[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.")
DATE_RE = re.compile(r"(\d{1,2}/\d{1,2}/\d{2,4})")
CODE_RE = re.compile(r"^\s*(.*?)\s+Code-([^\s]+)\s*$")


def _number(value: str) -> Decimal | None:
    if value == ".":
        return None
    try:
        return Decimal(value.replace(",", ""))
    except (InvalidOperation, ValueError):
        return None


def _parse_date(value: str) -> date:
    for fmt in ("%m/%d/%y", "%m/%d/%Y"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            pass
    raise ValueError(f"Unrecognized CFTC date: {value}")


def _values(line: str) -> list[Decimal | None]:
    return [_number(value) for value in NUMBER_RE.findall(line)]


def parse_cme_static_report(text: str) -> tuple[list[dict[str, Any]], date | None]:
    """Parse all market blocks without inventing missing numeric values."""
    lines = text.replace("\r\n", "\n").splitlines()
    rows: list[dict[str, Any]] = []
    publication_date = None
    current: dict[str, Any] | None = None
    for index, line in enumerate(lines):
        updated = re.search(r"Updated\s+(.+)$", line, re.IGNORECASE)
        if updated:
            try:
                publication_date = datetime.strptime(updated.group(1).strip(), "%B %d, %Y").date()
            except ValueError:
                pass
        match = CODE_RE.match(line)
        if match:
            current = {"market_name": match.group(1).strip(), "market_code": match.group(2).strip()}
            continue
        if current is None:
            continue
        report_match = re.search(r"POSITIONS AS OF\s+(\d{1,2}/\d{1,2}/\d{2,4})", line)
        if report_match:
            current["report_date"] = _parse_date(report_match.group(1))
            continue
        oi_match = re.search(r"^(?!.*CHANGE IN OPEN INTEREST).*?OPEN INTEREST:\s*([\d,]+|\.)", line)
        if oi_match:
            current["open_interest"] = _number(oi_match.group(1))
            continue
        if "COMMITMENTS" in line and index + 1 < len(lines):
            values = _values(lines[index + 1])
            if len(values) >= 9:
                current["noncommercial_long"], current["noncommercial_short"] = values[0:2]
                current["commercial_long"], current["commercial_short"] = values[3:5]
                current["nonreportable_long"], current["nonreportable_short"] = values[7:9]
                current["commitments"] = values
            continue
        if "CHANGES FROM" in line:
            date_match = DATE_RE.search(line)
            if date_match:
                current["previous_report_date"] = _parse_date(date_match.group(1))
            if "CHANGE IN OPEN INTEREST:" in line:
                value = re.search(r"CHANGE IN OPEN INTEREST:\s*([\d,.-]+)", line)
                current["change_in_open_interest"] = _number(value.group(1)) if value else None
            if index + 1 < len(lines):
                current["changes"] = _values(lines[index + 1])
            continue
        if line.strip().startswith("PERCENT OF OPEN INTEREST"):
            current["percent_of_open_interest"] = _values(lines[index + 1]) if index + 1 < len(lines) else []
            continue
        if line.strip().startswith("NUMBER OF TRADERS"):
            current["trader_counts"] = _values(lines[index + 1]) if index + 1 < len(lines) else []
            if current.get("report_date") and current.get("open_interest") is not None and current.get("commitments"):
                rows.append(current)
            current = None
    return rows, publication_date


def download_and_sync_cme(*, session: requests.Session | None = None, timeout: int | None = None) -> SyncRun:
    """Download the official page and upsert it without deleting existing data."""
    source, _ = DataSource.objects.get_or_create(
        dataset_code="cftc-cme-static",
        defaults={
            "name": "CFTC CME Futures Only (static table)",
            "endpoint": CME_STATIC_URL,
            "license_name": "CFTC public data / U.S. Government work",
        },
    )
    run = SyncRun.objects.create(source=source)
    try:
        response = (session or requests.Session()).get(
            CME_STATIC_URL,
            timeout=timeout or getattr(settings, "CFTC_API_TIMEOUT_SECONDS", 30),
            headers={"User-Agent": getattr(settings, "CFTC_USER_AGENT", "GlobalFuturesOI/0.1")},
        )
        response.raise_for_status()
        rows, publication_date = parse_cme_static_report(response.text)
        created = updated = 0
        with transaction.atomic():
            for values in rows:
                payload = dict(values)
                payload.pop("commitments", None)
                payload.pop("changes", None)
                payload.pop("percent_of_open_interest", None)
                payload.pop("trader_counts", None)
                payload.pop("previous_report_date", None)
                payload.pop("nonreportable_long", None)
                payload.pop("nonreportable_short", None)
                payload["source"] = source
                payload["report_type"] = COTReport.ReportType.LEGACY
                payload["publication_date"] = publication_date
                payload["contract_market_name"] = values["market_name"]
                payload["asset_group"] = "financials" if any(word in values["market_name"].upper() for word in ("INDEX", "DOLLAR", "EURO", "YEN", "POUND", "FRANC", "BITCOIN", "ETHER", "SOL")) else "commodities"
                report, was_created = COTReport.objects.update_or_create(
                    source=source,
                    report_type=COTReport.ReportType.LEGACY,
                    report_date=values["report_date"],
                    market_code=values["market_code"],
                    defaults=payload,
                )
                created += int(was_created)
                updated += int(not was_created)
                for group, long_key, short_key in (
                    ("noncommercial", "noncommercial_long", "noncommercial_short"),
                    ("commercial", "commercial_long", "commercial_short"),
                    ("nonreportable", "nonreportable_long", "nonreportable_short"),
                ):
                    if values.get(long_key) is not None or values.get(short_key) is not None:
                        COTPosition.objects.update_or_create(
                            report=report,
                            trader_group=group,
                            defaults={"long_position": values.get(long_key), "short_position": values.get(short_key)},
                        )
        run.records_seen = len(rows)
        run.records_created = created
        run.records_updated = updated
        run.status = SyncRun.Status.SUCCESS
    except Exception as exc:
        run.status = SyncRun.Status.FAILED
        run.error_message = str(exc)
        raise
    finally:
        run.finished_at = timezone.now()
        run.save(update_fields=["records_seen", "records_created", "records_updated", "status", "error_message", "finished_at"])
    return run
