"""Per-user LLM provider configuration with encrypted API-key storage."""

from __future__ import annotations

import ipaddress
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Mapping, Optional
from urllib.parse import urlparse

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .database import user_llm_configs
from .llm_service import LLMConfig, LLMGenerationError, LLMService


PROJECT_DIR = Path(__file__).absolute().parents[1]
KEY_PATH = PROJECT_DIR / "storage" / "llm_config.key"

PROVIDERS: Dict[str, dict] = {
    "openai": {
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "api_style": "responses",
        "model_placeholder": "填写账号可用的模型名",
    },
    "deepseek": {
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com",
        "api_style": "chat_completions",
        "model_placeholder": "填写 DeepSeek 模型名",
    },
    "qwen": {
        "label": "通义千问（DashScope）",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "api_style": "chat_completions",
        "model_placeholder": "填写 DashScope 模型名",
    },
    "moonshot": {
        "label": "Moonshot / Kimi",
        "base_url": "https://api.moonshot.cn/v1",
        "api_style": "chat_completions",
        "model_placeholder": "填写 Moonshot 模型名",
    },
    "custom": {
        "label": "其他 OpenAI 兼容接口",
        "base_url": "",
        "api_style": "chat_completions",
        "model_placeholder": "填写兼容接口的模型名",
    },
}


def provider_options() -> list:
    return [
        {
            "id": provider_id,
            "label": item["label"],
            "base_url": item["base_url"],
            "custom_base_url": provider_id == "custom",
            "model_placeholder": item["model_placeholder"],
        }
        for provider_id, item in PROVIDERS.items()
    ]


def _fernet() -> Fernet:
    configured_key = os.environ.get("KEXU_LLM_ENCRYPTION_KEY", "").strip().encode("ascii")
    if configured_key:
        key = configured_key
    else:
        KEY_PATH.parent.mkdir(parents=True, exist_ok=True)
        if not KEY_PATH.exists():
            key = Fernet.generate_key()
            try:
                with KEY_PATH.open("xb") as file:
                    file.write(key)
            except FileExistsError:
                key = KEY_PATH.read_bytes().strip()
        else:
            key = KEY_PATH.read_bytes().strip()
    try:
        return Fernet(key)
    except (TypeError, ValueError) as exc:
        raise RuntimeError("LLM 加密主密钥格式无效") from exc


def encrypt_api_key(api_key: str) -> str:
    return _fernet().encrypt(api_key.encode("utf-8")).decode("ascii")


def decrypt_api_key(encrypted_api_key: str) -> str:
    try:
        return _fernet().decrypt(encrypted_api_key.encode("ascii")).decode("utf-8")
    except (InvalidToken, UnicodeError, ValueError) as exc:
        raise LLMGenerationError("用户 LLM API Key 无法解密，请重新配置") from exc


def _validated_base_url(provider: str, requested_base_url: str) -> str:
    preset = PROVIDERS.get(provider)
    if not preset:
        raise ValueError("不支持的 LLM 厂商")
    if provider != "custom":
        return str(preset["base_url"])
    value = requested_base_url.strip().rstrip("/")
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("自定义 API 地址必须是有效的 HTTPS 地址")
    try:
        address = ipaddress.ip_address(parsed.hostname)
    except ValueError:
        address = None
    if address and (address.is_private or address.is_loopback or address.is_link_local or address.is_reserved):
        raise ValueError("自定义 API 地址不能指向本机或私有网络")
    return value


def get_user_llm_row(session: Session, user_id: int) -> Optional[Mapping[str, Any]]:
    return session.execute(
        select(user_llm_configs).where(user_llm_configs.c.user_id == user_id)
    ).mappings().first()


def public_user_llm_config(session: Session, user_id: int) -> dict:
    row = get_user_llm_row(session, user_id)
    if not row:
        environment = LLMService().status()
        return {
            **environment,
            "source": "environment" if environment["configured"] else "none",
            "base_url": "",
            "has_api_key": environment["configured"],
            "providers": provider_options(),
        }
    return {
        "configured": bool(row["encrypted_api_key"] and row["model"]),
        "provider": row["provider"],
        "model": row["model"],
        "base_url": row["base_url"] if row["provider"] == "custom" else PROVIDERS[row["provider"]]["base_url"],
        "has_api_key": bool(row["encrypted_api_key"]),
        "source": "user",
        "sdk_available": LLMService().status()["sdk_available"],
        "providers": provider_options(),
    }


def save_user_llm_config(
    session: Session,
    user_id: int,
    provider: str,
    model: str,
    api_key: str,
    base_url: str = "",
) -> dict:
    provider = provider.strip().lower()
    model = model.strip()
    if provider not in PROVIDERS:
        raise ValueError("不支持的 LLM 厂商")
    if len(model) < 2 or len(model) > 160:
        raise ValueError("模型名长度应为 2-160 个字符")
    resolved_base_url = _validated_base_url(provider, base_url)
    existing = get_user_llm_row(session, user_id)
    encrypted_key = (
        str(existing["encrypted_api_key"])
        if existing and str(existing["provider"]) == provider and not api_key.strip()
        else ""
    )
    if api_key.strip():
        if len(api_key.strip()) < 8 or len(api_key.strip()) > 500:
            raise ValueError("API Key 长度应为 8-500 个字符")
        encrypted_key = encrypt_api_key(api_key.strip())
    if not encrypted_key:
        raise ValueError("首次配置或切换服务商时必须填写新的 API Key")

    values = {
        "provider": provider,
        "base_url": resolved_base_url,
        "model": model,
        "encrypted_api_key": encrypted_key,
        "updated_at": datetime.now(),
    }
    if existing:
        session.execute(
            user_llm_configs.update().where(user_llm_configs.c.user_id == user_id).values(values)
        )
    else:
        session.execute(user_llm_configs.insert().values(user_id=user_id, **values))
    session.commit()
    return public_user_llm_config(session, user_id)


def delete_user_llm_config(session: Session, user_id: int) -> None:
    session.execute(delete(user_llm_configs).where(user_llm_configs.c.user_id == user_id))
    session.commit()


def user_llm_service(session: Session, user_id: int) -> LLMService:
    row = get_user_llm_row(session, user_id)
    if not row:
        return LLMService()
    preset = PROVIDERS.get(str(row["provider"]))
    if not preset:
        return LLMService()
    try:
        api_key = decrypt_api_key(str(row["encrypted_api_key"]))
    except LLMGenerationError:
        api_key = ""
    return LLMService(
        LLMConfig(
            api_key=api_key,
            base_url=str(row["base_url"]),
            model=str(row["model"]),
            timeout=60.0,
            max_input_chars=60_000,
            provider=str(row["provider"]),
            api_style=str(preset["api_style"]),
        )
    )
