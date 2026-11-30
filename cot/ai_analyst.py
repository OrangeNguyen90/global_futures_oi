from __future__ import annotations

import json
import logging
from datetime import date
from typing import Any

import requests
from django.conf import settings

from .analytics import analytics_snapshot
from .models import AIAnalysisReport, COTReport

logger = logging.getLogger("global_futures_oi.ai")
PROMPT_VERSION = "oi-analytics-v1"


def build_prompt(snapshot: dict[str, Any]) -> str:
    return (
        "Bạn là chuyên viên phân tích dữ liệu Futures. Chỉ được sử dụng JSON chỉ số đã xác minh bên dưới.\n"
        "Không được thêm số liệu, không dự báo chắc chắn và không suy diễn nguyên nhân như một sự kiện đã biết.\n\n"
        "Trả lời tiếng Việt theo đúng ba phần:\n"
        "1. DỮ LIỆU THỰC TẾ: nêu các giá trị và ngày báo cáo có trong JSON.\n"
        "2. NHẬN ĐỊNH: mô tả xu hướng OI/vị thế dựa trên chỉ số.\n"
        "3. GIẢ THUYẾT CẦN KIỂM CHỨNG: chỉ nêu khả năng, không khẳng định.\n"
        "Nếu dữ liệu thiếu hoặc lịch sử chưa đủ, nói rõ giới hạn.\n\n"
        "JSON chỉ số:\n" + json.dumps(snapshot, ensure_ascii=False, default=str)
    )


class OllamaClient:
    def __init__(self, session: requests.Session | None = None) -> None:
        self.session = session or requests.Session()
        self.base_url = settings.OLLAMA_BASE_URL.rstrip("/")
        self.model = settings.OLLAMA_MODEL

    def generate(self, prompt: str) -> str:
        response = self.session.post(f"{self.base_url}/api/generate", json={"model": self.model, "prompt": prompt, "stream": False}, timeout=settings.OLLAMA_TIMEOUT_SECONDS)
        response.raise_for_status()
        payload = response.json()
        text = payload.get("response") if isinstance(payload, dict) else None
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Ollama response không có trường response hợp lệ")
        return text.strip()


def generate_ai_report(*, as_of_date: date | None = None, market_code: str = "", client: OllamaClient | None = None, save: bool = True) -> AIAnalysisReport | dict[str, Any]:
    # COTReport has no recorded verification state or revision history, and a
    # prompt cannot guarantee that free-form model output contains only facts.
    # Do not present an unverified generation as a successful research report.
    if save:
        raise ValueError("Tạm ngưng báo cáo AI: chưa thể xác minh dữ liệu đầu vào và từng nhận định của mô hình.")
    reports = COTReport.objects.all()
    if as_of_date:
        reports = reports.filter(report_date__lte=as_of_date)
    snapshot = analytics_snapshot(reports, market_code=market_code)
    if not snapshot["as_of_report_date"]:
        raise ValueError("Không có dữ liệu OI đã lưu để phân tích")
    prompt = build_prompt(snapshot)
    return {"prompt": prompt, "snapshot": snapshot,
            "warning": "Dữ liệu xem trước chưa được xác minh cho báo cáo AI; as_of chỉ lọc ngày báo cáo."}
def _ollama_check_connection(self: OllamaClient) -> None:
    """Verify Ollama is reachable and the configured model is installed."""
    response = self.session.get(f"{self.base_url}/api/tags", timeout=min(settings.OLLAMA_TIMEOUT_SECONDS, 10))
    response.raise_for_status()
    payload = response.json()
    models = payload.get("models", []) if isinstance(payload, dict) else []
    names = {item.get("name") for item in models if isinstance(item, dict)}
    if names and not any(name == self.model or (isinstance(name, str) and name.split(":", 1)[0] == self.model.split(":", 1)[0]) for name in names):
        raise RuntimeError(f"Model Ollama chưa được cài: {self.model}. Chạy `ollama list` để kiểm tra.")


_ollama_generate = OllamaClient.generate
OllamaClient.check_connection = _ollama_check_connection


def _checked_ollama_generate(self: OllamaClient, prompt: str) -> str:
    self.check_connection()
    return _ollama_generate(self, prompt)


OllamaClient.generate = _checked_ollama_generate
