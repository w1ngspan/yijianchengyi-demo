"""Check persisted draft and confirmation state with a synthetic upstream."""

import json
import time
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import PROJECT_ROOT, Settings
from app.main import create_app
from app.providers.chat_completions import ChatCompletionsProvider
from app.providers.validation import extract_fields
from app.services import analysis


@pytest.mark.parametrize("case", ["A", "D", "unsafe", "timeout", "fallback"])
def test_reopen_unconfirmed_draft(case, tmp_path, monkeypatch):
    name = "A" if case in ("A", "fallback") else "D"
    raw = (PROJECT_ROOT / f"docs/poster-analysis/samples/{name}.txt").read_text(encoding="utf-8")
    config = Settings(
        _env_file=None,
        app_env="test",
        llm_mode="real",
        llm_max_retries=0,
        llm_base_url="https://model.invalid/v1",
        llm_api_key="test",
        llm_model="test",
        llm_fallback_to_mock=case == "fallback",
        data_dir=tmp_path / "data",
        database_path=tmp_path / "draft.db",
    )

    def respond(request):
        if case in ("timeout", "fallback"):
            raise httpx.ReadTimeout("synthetic")
        fields = extract_fields({"rawText": raw})
        if name == "D":
            fields["body"] = "本次会议讨论订单整理、库存核对和客服反馈的协同工作。"
            if case != "unsafe":
                fields["body"] += "报名费为30元，负责人为王小明。"
        data = dict(
            intentType="event",
            summary="请核对",
            recommendedTemplateIds=[],
            fields=fields,
            facts=[],
            warnings=[],
            missingFields=[],
            questions=[],
        )
        return httpx.Response(
            200,
            json={"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(data)}}]},
        )

    provider = ChatCompletionsProvider(httpx.MockTransport(respond))
    monkeypatch.setattr(analysis, "ChatCompletionsProvider", lambda: provider)
    with TestClient(create_app(config)) as client:
        client.post("/api/session").raise_for_status()
        created = client.post(
            "/api/tasks", json={"scenario": "poster", "rawText": raw, "assetIds": []}
        )
        created.raise_for_status()
        task = created.json()
        url = "/api/tasks/" + task["id"]
        response = client.post(
            url + "/analyze",
            json={"expectedRevision": task["revision"]},
            headers={"Idempotency-Key": str(uuid4())},
        )
        response.raise_for_status()
        job = response.json()
        for _ in range(250):
            job = client.get("/api/jobs/" + job["id"]).json()
            if job["status"] not in {"queued", "running"}:
                break
            time.sleep(0.02)
        saved = client.get(url).json()
        assert saved["rawText"] == raw and saved["confirmedRevision"] is None
        if case in ("unsafe", "timeout"):
            assert job["status"] == "failed"
            assert job["error"]["code"] == (
                "MODEL_UNAVAILABLE" if case == "timeout" else "MODEL_OUTPUT_INVALID"
            )
            assert saved["fields"] == task["fields"] and saved["analysis"] is None
            assert saved["revision"] == task["revision"]
        else:
            assert job["status"] == "succeeded"
            assert saved["analysisMode"] == ("mock" if case == "fallback" else "real")
            if case == "fallback":
                assert "回退 Mock" in saved["analysis"]["warnings"][0]
            if case == "D":
                assert "精简" in saved["analysis"]["warnings"][0]
                assert saved["fields"]["body"].endswith("报名费为30元，负责人为王小明。")
                assert "王小明" in [fact["value"] for fact in saved["analysis"]["facts"]]
