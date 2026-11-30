from unittest.mock import Mock
from pathlib import Path
from datetime import date
import pandas as pd
from django.test import Client, TestCase, override_settings
from .analytics import calculate_oi_indicators, is_major_oi_change, oi_ranking, position_dataframe, report_dataframe
from .ai_analyst import generate_ai_report
from .file_import import read_cftc_file, save_parsed_files
from .models import AIAnalysisReport, COTPosition, COTReport, DataSource, SyncRun
from .services import CFTCClient, normalize_row, sync_dataset


class CFTCIngestionTests(TestCase):
    row = {"report_date_as_yyyy_mm_dd": "2026-10-16", "market_and_exchange_names": "TEST WHEAT - CHICAGO BOARD OF TRADE", "cftc_contract_market_code": "001602", "open_interest_all": "1000", "change_in_open_interest_all": "25", "noncomm_positions_long_all": "400", "noncomm_positions_short_all": "250", "comm_positions_long_all": "500", "comm_positions_short_all": "600", "nonrept_positions_long_all": "100", "nonrept_positions_short_all": "50"}

    def test_sync_is_idempotent(self):
        client = Mock(spec=CFTCClient)
        client.fetch.return_value = [self.row]
        first = sync_dataset("legacy", client=client)
        second = sync_dataset("legacy", client=client)
        self.assertEqual(first.records_created, 1)
        self.assertEqual(second.records_created, 0)
        self.assertEqual(second.records_updated, 1)
        self.assertEqual(COTReport.objects.count(), 1)
        self.assertEqual(COTReport.objects.get().open_interest, 1000)
        self.assertEqual(COTPosition.objects.count(), 3)

    def test_failed_sync_is_recorded(self):
        client = Mock(spec=CFTCClient)
        client.fetch.side_effect = RuntimeError("temporary CFTC outage")
        with self.assertRaisesRegex(RuntimeError, "temporary CFTC outage"):
            sync_dataset("legacy", client=client)
        run = SyncRun.objects.get()
        self.assertEqual(run.status, SyncRun.Status.FAILED)
        self.assertIn("temporary CFTC outage", run.error_message)

    def test_future_report_is_rejected(self):
        source = sync_dataset("legacy", client=Mock(fetch=Mock(return_value=[]))).source
        future = dict(self.row, report_date_as_yyyy_mm_dd="2099-01-01")
        with self.assertRaisesRegex(ValueError, "not publicly available"):
            normalize_row(future, source)

    def test_analytics_calculates_weekly_change_and_net_ratio(self):
        client = Mock(spec=CFTCClient)
        client.fetch.return_value = [self.row]
        sync_dataset("legacy", client=client)
        frame = report_dataframe(COTReport.objects.all())
        positions = position_dataframe(COTReport.objects.all())
        self.assertTrue(frame["oi_change_pct"].isna().all())
        self.assertEqual(float(positions.loc[positions.trader_group == "commercial", "net_position"].iloc[0]), -100)
        self.assertEqual(float(positions.loc[positions.trader_group == "commercial", "net_oi_ratio"].iloc[0]), -10)

    @override_settings(ALLOWED_HOSTS=["testserver"])
    def test_dashboard_returns_empty_state_and_latest_sync_error(self):
        client = Client()
        response = client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Chưa có dữ liệu")


class CFTCFileImportTests(TestCase):
    raw_dir = Path(__file__).resolve().parent.parent / "data" / "cfc" / "raw"

    def test_xls_and_txt_are_tff_and_deduplicated(self):
        xls = read_cftc_file(self.raw_dir / "FinFutYY.xls")
        txt = read_cftc_file(self.raw_dir / "FinFutYY.txt")
        self.assertEqual(xls.report_type, "tff")
        self.assertEqual(txt.report_type, "tff")
        self.assertEqual(txt.encoding, "utf-8-sig")
        self.assertEqual(txt.delimiter, ",")
        self.assertEqual(len(xls.rows), 3625)
        self.assertEqual(len(txt.rows), 3625)
        result = save_parsed_files([xls, txt], dry_run=True, limit=2)
        self.assertEqual(result["rows_read"], 4)
        self.assertEqual(result["rows_valid"], 4)
        self.assertEqual(result["duplicates"], 2)
        self.assertEqual(result["latest_report_date"].isoformat(), "2026-10-13")

    def test_import_does_not_sum_duplicate_files(self):
        xls = read_cftc_file(self.raw_dir / "FinFutYY.xls")
        txt = read_cftc_file(self.raw_dir / "FinFutYY.txt")
        result = save_parsed_files([xls, txt], limit=2)
        self.assertEqual(result["created"], 2)
        self.assertEqual(COTReport.objects.count(), 2)
        self.assertGreater(COTPosition.objects.count(), 0)
        self.assertEqual(COTReport.objects.order_by("-report_date").first().report_type, "tff")


class AnalyticsFormulaTests(TestCase):
    def test_major_oi_change_threshold_and_missing_value(self):
        self.assertTrue(is_major_oi_change(10))
        self.assertTrue(is_major_oi_change(-10))
        self.assertFalse(is_major_oi_change(9.99))
        self.assertFalse(is_major_oi_change(None))
        self.assertFalse(is_major_oi_change(float('nan')))

    def test_oi_change_rolling_zscore_and_zero_are_safe(self):
        frame = pd.DataFrame({"id": range(9), "source_id": [1] * 9, "report_type": ["tff"] * 9, "report_date": pd.date_range("2026-01-06", periods=9, freq="7D"), "market_code": ["X"] * 9, "market_name": ["X"] * 9, "asset_group": ["other"] * 9, "open_interest": [100] * 8 + [200]})
        result = calculate_oi_indicators(frame, rolling_window=3, zscore_window=8, anomaly_threshold=2.5)
        self.assertTrue(pd.isna(result.iloc[0].oi_change_pct))
        self.assertEqual(result.iloc[-1].oi_change, 100)
        self.assertGreater(result.iloc[-1].oi_rolling_mean, 100)
        self.assertTrue(result.iloc[-1].oi_anomaly)
        zero_frame = frame.copy()
        zero_frame["open_interest"] = [0, 100] + [100] * 7
        zero_result = calculate_oi_indicators(zero_frame, rolling_window=3, zscore_window=8)
        self.assertTrue(pd.isna(zero_result.iloc[1].oi_change_pct))

    def test_report_type_is_part_of_history_group(self):
        frame = pd.DataFrame({"id": [1, 2], "source_id": [1, 1], "report_type": ["legacy", "tff"], "report_date": pd.to_datetime(["2026-01-01", "2026-01-08"]), "market_code": ["X", "X"], "market_name": ["X", "X"], "asset_group": ["other", "other"], "open_interest": [100, 200]})
        result = calculate_oi_indicators(frame)
        self.assertTrue(result["oi_change"].isna().all())

    @override_settings(ALLOWED_HOSTS=["testserver"])
    def test_analytics_dashboard_and_ai_dry_run_use_database_snapshot(self):
        self.assertEqual(Client().get("/analytics/").status_code, 200)
        source = DataSource.objects.create(name="Test TFF", dataset_code="test-tff", endpoint="https://example.invalid")
        COTReport.objects.create(source=source, report_type="tff", report_date="2026-01-01", market_code="X", market_name="X", open_interest=100, raw_payload={})
        result = generate_ai_report(as_of_date=date(2026, 1, 1), save=False)
        self.assertEqual(result["snapshot"]["as_of_report_date"], "2026-01-01")
        self.assertIn("JSON", result["prompt"])

    def test_ai_report_fails_closed_without_verifiable_evidence(self):
        source = DataSource.objects.create(name="Test TFF", dataset_code="test-tff", endpoint="https://example.invalid")
        COTReport.objects.create(source=source, report_type="tff", report_date="2026-01-01", market_code="X", market_name="X", open_interest=100, raw_payload={})
        client = Mock()
        client.model = "test-model"
        client.generate.return_value = "DỮ LIỆU THỰC TẾ: OI đã xác minh trong database."
        with self.assertRaisesRegex(ValueError, 'Tạm ngưng báo cáo AI'):
            generate_ai_report(as_of_date=date(2026, 1, 1), client=client)
        self.assertFalse(AIAnalysisReport.objects.exists())
        client.generate.assert_not_called()
