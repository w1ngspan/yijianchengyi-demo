"""Single-recipient Huawei Cloud Message & SMS verification, X-WSSE over HTTPS."""

import base64
import hashlib
import json
import re
import secrets
from datetime import UTC, datetime
from urllib.parse import urlsplit

import httpx

from app.config import Settings
from app.errors import ApiError


def _endpoint(settings: Settings) -> str | None:
    # Only send application credentials to the provider's HTTPS gateway.
    try:
        url = urlsplit((settings.huawei_sms_endpoint or "").strip())
        if (
            url.scheme == "https"
            and re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)*\.myhuaweicloud\.com", url.hostname or "")
            and url.port in (None, 443)
            and url.username is None
            and url.password is None
            and not url.query
            and not url.fragment
            and url.path in ("", "/", "/sms/batchSendSms/v1")
        ):
            return f"https://{url.hostname}/sms/batchSendSms/v1"
    except ValueError:
        pass
    return None


def configured(settings: Settings) -> bool:
    return bool(
        settings.sms_provider == "huawei"
        and _endpoint(settings)
        and settings.huawei_sms_app_key
        and re.fullmatch(r"[A-Za-z0-9_-]+", settings.huawei_sms_app_key.get_secret_value())
        and settings.huawei_sms_app_secret
        and settings.huawei_sms_app_secret.get_secret_value().strip()
        and (settings.huawei_sms_sender or "").strip()
        and (settings.huawei_sms_template_id or "").strip()
    )


def send(settings: Settings, address: str, code: str) -> None:
    endpoint = _endpoint(settings)
    key, secret = settings.huawei_sms_app_key, settings.huawei_sms_app_secret
    if not (endpoint and key and secret and configured(settings)):
        raise ApiError(503, "SMS_NOT_CONFIGURED", "短信验证码尚未配置")
    created = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    nonce = secrets.token_hex(16)
    digest = hashlib.sha256((nonce + created + secret.get_secret_value()).encode()).digest()
    headers = {
        "Authorization": 'WSSE realm="SDP",profile="UsernameToken",type="Appkey"',
        "X-WSSE": (
            f'UsernameToken Username="{key.get_secret_value()}", '
            f'PasswordDigest="{base64.b64encode(digest).decode("ascii")}", '
            f'Nonce="{nonce}", Created="{created}"'
        ),
    }
    form = {
        "from": settings.huawei_sms_sender,
        "to": "+86" + address,
        "templateId": settings.huawei_sms_template_id,
        "templateParas": json.dumps([code]),
    }
    if settings.huawei_sms_signature:
        form["signature"] = settings.huawei_sms_signature
    try:
        response = httpx.post(
            endpoint,
            data=form,
            headers=headers,
            timeout=10,
            follow_redirects=False,
            trust_env=False,
        )
        response.raise_for_status()
        data = response.json()
        results = data.get("result") if isinstance(data, dict) else None
        if (
            isinstance(results, list)
            and len(results) == 1
            and isinstance(results[0], dict)
            and data.get("code") == "000000"
            and results[0].get("status") == "000000"
            and results[0].get("smsMsgId")
        ):
            return
    except (httpx.HTTPError, ValueError):
        pass
    # Never surface the provider response, request, phone number or credentials.
    raise ApiError(503, "VERIFICATION_SEND_FAILED", "短信验证码发送失败，请稍后重试")
