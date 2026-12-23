"""Opt-in loopback check. Run from backend with PYTHONPATH=.:../scripts."""

import json
import tempfile
import time
from pathlib import Path
from uuid import uuid4

import verify_2b_real as verify
from fastapi.testclient import TestClient

from app.config import PROJECT_ROOT
from app.main import create_app
from app.providers.validation import extract_fields

PLAIN = "请做一张秋日读书会海报。交流阅读经验。在图书馆一楼交流区。11月4号5点14分开始。"


def single(client, name):
    raw = (
        PLAIN
        if name == "plain"
        else (PROJECT_ROOT / f"docs/poster-analysis/samples/{name}.txt").read_text(encoding="utf-8")
    )
    response = client.post(
        "/api/tasks", json=dict(rawText=raw, assetIds=[], style=None, scenario="poster")
    )
    response.raise_for_status()
    task = response.json()
    url = "/api/tasks/" + task["id"]
    response = client.post(
        url + "/analyze",
        json={"expectedRevision": task["revision"]},
        headers={"Idempotency-Key": str(uuid4())},
    )
    response.raise_for_status()
    job = verify.job_wait(client, response.json())
    saved = client.get(url).json()
    result = saved.get("analysis") or {}
    fields = result.get("fields", {})
    valid = (
        job["status"] == "succeeded"
        and saved["analysisMode"] == "real"
        and saved["confirmedRevision"] is None
        and saved["rawText"] == raw
    )
    if name == "plain":
        valid &= (
            fields.get("title") == "秋日读书会"
            and fields.get("body") == raw.split("。", 1)[1]
            and fields.get("time") == "11月4号5点14分"
            and fields.get("location") == "图书馆一楼交流区"
        )
    elif name == "D":
        facts = {fact["value"] for fact in result.get("facts", [])}
        valid &= (
            {"王小明", "30元", "科创楼201室", "示例企业运营部", "2027年5月12日14:00"} <= facts
            and 0 < len(fields.get("body", "")) <= 160
            and any("精简" in notice for notice in result.get("warnings", []))
        )
    else:
        valid &= fields == extract_fields({"rawText": raw})
    return valid, saved.get("analysisMode"), (job.get("error") or {}).get("code"), fields


def main():
    with tempfile.TemporaryDirectory() as directory:
        settings = verify.config(Path(directory), "http://127.0.0.1:11434/v1").model_copy(
            update={"llm_cpu_compact": True}
        )
        with TestClient(create_app(settings)) as client:
            client.post("/api/session").raise_for_status()
            failed = []
            for name in ("plain", "A", "B", "D", "plan6"):
                start = time.monotonic()
                if name == "plan6":
                    response = verify.plan_case(client, verify.COMPLETE)
                    data = response["response"]
                    output = data.get("plan") or {}
                    mode = data.get("analysisMode")
                    code = (data.get("error") or {}).get("code")
                    ok = (
                        response["http"] == 200
                        and mode == "real"
                        and data.get("status") == "needs_confirmation"
                        and len(output.get("pages", [])) == 6
                    )
                else:
                    ok, mode, code, output = single(client, name)
                print(
                    json.dumps(
                        dict(
                            case=name,
                            ok=ok,
                            mode=mode,
                            code=code,
                            elapsed=round(time.monotonic() - start, 2),
                            output=output,
                        ),
                        ensure_ascii=False,
                    ),
                    flush=True,
                )
                if not ok:
                    failed.append(name)
            if failed:
                raise SystemExit(f"复验未通过 {failed}")


if __name__ == "__main__":
    main()
