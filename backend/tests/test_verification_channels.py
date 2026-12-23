"""Exercise the two registration transports with no external I/O or credentials."""

import json
import re
import smtplib
import ssl
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

AUTH = "/api/v2/auth"
PHONE = "13800000001"
EMAIL = "person@example.org"
MAIL = {
    "smtp_host": "smtp.example.invalid",
    "smtp_user": "sender@example.org",
    "smtp_password": "test-only-mail",
}
SMS = {
    "sms_provider": "huawei",
    "huawei_sms_endpoint": "https://smsapi.cn-north-4.myhuaweicloud.com:443",
    "huawei_sms_app_key": "TestApp",
    "huawei_sms_app_secret": "test-only-sms",
    "huawei_sms_sender": "csms12345678",
    "huawei_sms_template_id": "template1",
    "huawei_sms_signature": "示例签名",
}


@contextmanager
def site(tmp_path, mode="live", env="production", **overrides):
    settings = Settings(
        _env_file=None,
        app_env=env,
        verification_mode=mode,
        data_dir=tmp_path,
        database_path=tmp_path / "app.db",
        cookie_secure=True,
        app_allowed_origins="https://testserver",
        **overrides,
    )
    with TestClient(
        create_app(settings),
        base_url="https://testserver",
        headers={"Origin": "https://testserver"},
    ) as client:
        assert client.post("/api/session").status_code == 200
        yield client


def send(client, address, purpose="register"):
    return client.post(f"{AUTH}/verification", json={"address": address, "purpose": purpose})


def age(client):
    past = (datetime.now(UTC) - timedelta(seconds=61)).isoformat()
    with client.app.state.studio.db.transaction() as db:
        db.execute("UPDATE verification_codes SET created_at=?", (past,))
        db.execute("UPDATE verification_dispatches SET created_at=?", (past,))


def register(client, address, challenge, code):
    return client.post(
        f"{AUTH}/register",
        json=dict(
            address=address,
            password="example-password",
            code=code,
            challengeId=challenge,
            nickname="创作者",
        ),
    )


@pytest.fixture
def outbox(monkeypatch):
    messages = []

    class SMTP:
        def __init__(self, host, port, timeout, context=None):
            assert host == MAIL["smtp_host"] and timeout > 0
            self.secure = bool(context and context.check_hostname)
            assert self.secure == (port == 465)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def starttls(self, *, context):
            assert not self.secure and context.verify_mode == ssl.CERT_REQUIRED
            self.secure = True

        def login(self, user, password):
            assert self.secure and user == MAIL["smtp_user"] and password == MAIL["smtp_password"]

        def send_message(self, msg, from_addr, to_addrs):
            assert from_addr == MAIL["smtp_user"]
            assert to_addrs == [EMAIL] and msg["To"] == EMAIL
            messages.append(re.search(r"\b[0-9]{6}\b", msg.get_content()).group())
            return {}

    def deliver(request):
        assert request.url == "https://smsapi.cn-north-4.myhuaweicloud.com/sms/batchSendSms/v1"
        assert request.headers["authorization"].startswith("WSSE ")
        assert 'Username="TestApp"' in request.headers["x-wsse"]
        assert "test-only-sms" not in str(request.headers)
        form = parse_qs(request.content.decode())
        assert form["to"] == ["+86" + PHONE]
        assert form["templateId"] == ["template1"]
        assert form["from"] == ["csms12345678"]
        assert form["signature"] == ["示例签名"]
        (code,) = json.loads(form["templateParas"][0])
        assert re.fullmatch("[0-9]{6}", code)
        messages.append(code)
        return httpx.Response(
            200, json={"code": "000000", "result": [{"status": "000000", "smsMsgId": "msg1"}]}
        )

    def post(url, **kwargs):
        assert kwargs.pop("trust_env") is False and kwargs.pop("follow_redirects") is False
        with httpx.Client(transport=httpx.MockTransport(deliver)) as client:
            return client.post(url, **kwargs)

    monkeypatch.setattr(smtplib, "SMTP", SMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", SMTP)
    monkeypatch.setattr(httpx, "post", post)
    return messages


@pytest.mark.parametrize(
    ("recipient", "address", "transport", "options"),
    [
        (" Person@EXAMPLE.ORG ", EMAIL, "smtp", MAIL),
        (EMAIL, EMAIL, "smtp", {**MAIL, "smtp_port": 587}),
        ("+86 " + PHONE, PHONE, "sms", SMS),
    ],
)
def test_registration_login_and_reset(tmp_path, outbox, recipient, address, transport, options):
    with site(tmp_path, mode="smtp" if transport == "smtp" else "live", **options) as client:
        identity = client.get(f"{AUTH}/me").json()
        assert identity["verificationChannels"] == {
            "email": transport == "smtp",
            "sms": transport == "sms",
        }
        issued = send(client, recipient)
        assert issued.status_code == 200
        assert set(issued.json()) == {"mode", "challengeId", "expiresIn"}
        assert issued.json()["mode"] == transport
        assert send(client, address, "reset").status_code == 429
        assert len(outbox) == 1
        assert register(client, address, issued.json()["challengeId"], outbox[0]).status_code == 201
        assert client.get(f"{AUTH}/me").json()["account"]["address"] == address
        assert client.post(f"{AUTH}/logout").status_code == 200
        assert (
            client.post(
                f"{AUTH}/login", json={"address": recipient, "password": "example-password"}
            ).status_code
            == 200
        )
        age(client)
        verification = send(client, address, "reset").json()
        assert len(outbox) == 2
        payload = dict(
            address=recipient,
            password="changed-password",
            code=outbox[1],
            challengeId=verification["challengeId"],
        )
        assert client.post(f"{AUTH}/reset-password", json=payload).status_code == 200
        assert client.post("/api/session").status_code == 200
        assert (
            client.post(
                f"{AUTH}/login", json={"address": address, "password": "changed-password"}
            ).status_code
            == 200
        )
        assert client.post(f"{AUTH}/reset-password", json=payload).status_code == 422


@pytest.mark.parametrize("mode", ["development", "smtp", "live"])
def test_closed_channels_fail_safely_in_production(tmp_path, mode):
    with site(tmp_path, mode=mode, smtp_password="test-only", sms_provider="huawei") as client:
        me = client.get(f"{AUTH}/me")
        assert me.json()["verificationChannels"] == {"sms": False, "email": False}
        assert "test-only" not in me.text
        for address in (PHONE, EMAIL):
            r = send(client, address)
            assert r.status_code == 503 and "developmentCode" not in r.text


@pytest.mark.parametrize(
    "failure", ["timeout", "reject", "recipient", "missing", "redirect", "non_json"]
)
def test_failed_sms_does_not_activate_code_or_destroy_previous(
    tmp_path, outbox, monkeypatch, failure
):
    with site(tmp_path, **SMS) as client:
        first = send(client, PHONE).json()
        age(client)

        def fail(url, **kwargs):
            if failure == "timeout":
                raise httpx.ReadTimeout("test-only-sms")
            if failure == "redirect":
                return httpx.Response(
                    302,
                    request=httpx.Request("POST", url),
                    headers={"Location": "https://example.org"},
                )
            if failure == "non_json":
                return httpx.Response(200, request=httpx.Request("POST", url), text="test-only-sms")
            data = {
                "code": "E000000" if failure == "reject" else "000000",
                "description": "test-only-sms",
                "result": []
                if failure == "missing"
                else [
                    {"status": "E200015" if failure == "recipient" else "000000", "smsMsgId": "msg"}
                ],
            }
            return httpx.Response(200, request=httpx.Request("POST", url), json=data)

        monkeypatch.setattr(httpx, "post", fail)
        response = send(client, PHONE)
        assert (
            response.status_code == 503
            and response.json()["error"]["code"] == "VERIFICATION_SEND_FAILED"
        )
        assert "test-only" not in response.text and PHONE not in response.text
        assert "challengeId" not in response.text and "developmentCode" not in response.text
        assert send(client, PHONE).status_code == 429
        assert register(client, PHONE, first["challengeId"], outbox[0]).status_code == 201


def test_starttls_failure_never_authenticates(tmp_path, outbox, monkeypatch):
    def tls_error(*args, **kw):
        raise smtplib.SMTPNotSupportedError("test-only-mail")

    monkeypatch.setattr(smtplib.SMTP, "starttls", tls_error)
    with site(tmp_path, smtp_port=587, **MAIL) as client:
        r = send(client, EMAIL)
        assert r.status_code == 503 and "test-only" not in r.text and not outbox


def test_channel_budget_and_bad_addresses(tmp_path, outbox):
    with site(tmp_path, **SMS, **MAIL, verification_sms_daily_limit=1) as client:
        for value in [
            "+86 1234",
            "13800000001,13800000002",
            "a,b@example.org",
            "a..b@example.org",
            "A<me@example.org>",
        ]:
            assert send(client, value).status_code == 422
        assert send(client, PHONE).status_code == 200
        assert send(client, "13800000002").status_code == 429
        assert send(client, EMAIL).status_code == 200
        assert len(outbox) == 2


@pytest.mark.parametrize(
    "gateway",
    [
        "http://smsapi.cn-north-4.myhuaweicloud.com",
        "https://bad.example.org",
        "https://smsapi.cn-north-4.myhuaweicloud.com@bad.example.org",
        "https://example.myhuaweicloud.com/foo",
    ],
)
def test_rejects_bad_gateway_without_sending(tmp_path, outbox, gateway):
    with site(tmp_path, **{**SMS, "huawei_sms_endpoint": gateway}) as client:
        assert client.get(f"{AUTH}/me").json()["verificationChannels"]["sms"] is False
        assert send(client, PHONE).status_code == 503 and not outbox


def test_development_challenge_cannot_cross_into_production(tmp_path):
    with site(tmp_path, mode="development", env="test") as client:
        assert client.get(f"{AUTH}/me").json()["verificationChannels"] == {
            "email": True,
            "sms": True,
        }
        verification = send(client, EMAIL).json()
    with site(tmp_path, **MAIL) as client:
        assert (
            register(
                client, EMAIL, verification["challengeId"], verification["developmentCode"]
            ).status_code
            == 422
        )
