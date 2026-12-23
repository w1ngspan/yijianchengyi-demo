import asyncio
import json
import time
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.providers.chat_completions import ChatCompletionsProvider
from app.providers.mock import MockProvider
from app.providers.validation import conflicting_labeled_values, extract_fields
from app.services.templates import load_templates

ROOT = Path(__file__).resolve().parents[2]
CTA = "立即评估你的AI落地场景"


@pytest.mark.parametrize("sample", ("A", "B"))
def test_poster_api_recommends_templates_in_mock_mode(tmp_path, sample):
    raw = (ROOT / f"docs/poster-analysis/samples/{sample}.txt").read_text(encoding="utf-8")
    settings = Settings(
        _env_file=None, app_env="test", llm_mode="mock",
        data_dir=tmp_path / "data", database_path=tmp_path / "poster.db",
    )
    with TestClient(create_app(settings)) as client:
        assert client.post("/api/session").status_code == 200
        created = client.post("/api/tasks", json={
            "scenario": "poster", "rawText": raw, "assetIds": [],
        })
        assert created.status_code == 201, created.text
        task = created.json()
        task_path = f"/api/tasks/{task['id']}"
        submitted = client.post(
            f"{task_path}/analyze", json={"expectedRevision": task["revision"]},
            headers={"Idempotency-Key": str(uuid4())},
        )
        assert submitted.status_code == 202, submitted.text
        job_path = f"/api/jobs/{submitted.json()['id']}"
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            job = client.get(job_path).json()
            if job["status"] not in {"queued", "running"}:
                break
            time.sleep(0.01)
        assert job["status"] == "succeeded", job
        result = client.get(task_path).json()
        assert result["analysisMode"] == "mock"
        assert result["analysis"]["recommendedTemplateIds"]
        assert result["templateId"] is None
        assert result["rawText"] == raw
        assert result["fields"]["body"].count(CTA) == 1


@pytest.mark.parametrize("sample", ("A", "B"))
def test_poster_samples_recommend_templates_and_use_the_same_remote_extraction(sample):
    raw = (ROOT / f"docs/poster-analysis/samples/{sample}.txt").read_text(encoding="utf-8")
    task = {"rawText": raw, "scenario": "poster", "style": None, "fields": {}}
    templates = load_templates(ROOT / "templates")
    mock_settings = Settings(_env_file=None, app_env="test", llm_mode="mock")
    expected = asyncio.run(MockProvider().analyze(task, templates, None, mock_settings))
    fields = expected["fields"]
    assert expected["recommendedTemplateIds"]
    assert fields["title"] == "AI赋能中小企业降本增效"
    assert fields["subtitle"] == "3个抓手，让效率提升看得见"
    assert fields["body"].endswith("\n" + CTA)
    assert fields["body"].count(CTA) == 1
    assert fields["time"] == fields["organizer"] == ""
    if sample == "A":
        assert fields["body"] == f"①流程自动化 ②数据辅助决策 ③客户服务智能化\n{CTA}"
    else:
        assert fields["body"].startswith("流程自动化：自动汇总订单，减少重复录入。")

    requests = []

    def handler(request):
        messages = json.loads(request.content)["messages"]
        requests.append(json.loads(messages[-1]["content"]))
        return httpx.Response(200, json={"choices": [{
            "finish_reason": "stop",
            "message": {"content": json.dumps(expected, ensure_ascii=False)},
        }]})

    remote_settings = Settings(
        _env_file=None, app_env="test", llm_mode="real",
        llm_base_url="https://model.invalid/v1", llm_api_key="test-only",
        llm_model="transport-test", llm_max_retries=0,
    )
    remote = ChatCompletionsProvider(httpx.MockTransport(handler))
    result = asyncio.run(remote.analyze(task, templates, None, remote_settings))
    assert result["fields"] == fields
    assert len(requests) == 1
    assert requests[0]["extractedFields"] == fields
    assert task["rawText"] == raw
    if sample == "A":
        assert requests[0]["rawText"] == "\n".join(filter(None, fields.values()))
    else:
        assert requests[0]["rawText"] == raw


def test_poster_body_keeps_source_order_and_puts_action_last():
    fields = extract_fields({"rawText": (
        "- 行动号召：立即报名\n"
        "- 核心要点：①领取资料\n"
        "- 正文：正文提到核心信息：这仍是一句话。\n第二行。\n"
        "- 核心信息：②现场交流\n"
        "- 核心要点：①领取资料\n"
        "- 主视觉：用蓝色背景\n"
        "- 底部落款：品牌和日期占位"
    )})
    assert fields["body"] == "①领取资料\n正文提到核心信息：这仍是一句话。\n第二行。\n②现场交流\n立即报名"
    assert fields["time"] == fields["organizer"] == ""


def test_poster_labels_keep_only_body_and_skip_a_repeated_call_to_action():
    assert extract_fields({"rawText": "正文：短文。"})["body"] == "短文。"
    fields = extract_fields({"rawText": "正文：欢迎参加。立即报名。\n行动号召：立即报名"})
    assert fields["body"] == "欢迎参加。立即报名。"


def test_title_aliases_report_conflicts_and_ignore_instruction_lists():
    task = {"rawText": (
        "1. 必须包含主标题：这里是要求示例\n"
        "- 标题：第一个标题\n- 主标题：第二个标题\n- 核心信息：活动介绍"
    )}
    assert extract_fields(task)["title"] == ""
    assert conflicting_labeled_values(task) == {"title": ("第一个标题", "第二个标题")}
    assert extract_fields(task)["body"] == "活动介绍"


def test_explicit_body_clear_takes_precedence_over_added_labels():
    fields = extract_fields({
        "rawText": "核心信息：内容\n行动号召：立即报名",
        "fields": {"body": ""},
        "userEditedFields": ["body"],
    })
    assert fields["body"] == ""
