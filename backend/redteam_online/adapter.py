"""在线红队的可注入模型适配边界（CF-204）。

业务主路径（CF-050 网关与 CF-080 助手端口）保持不变；在线红队只依赖这里
定义的最小协议：

* :class:`OnlineExtractionClient`：给定系统提示词与线索文本，返回模型原始
  JSON 映射（未经 Schema 校验，校验由运行器完成）；
* :class:`OnlineAssistantClient`：给定系统提示词与问题，返回
  ``{"answer": str, "tool_calls": [...]}`` 原始映射。

两个适配器实现：

* :class:`HttpOnlineModelClient`：OpenAI 兼容 ``/chat/completions`` 端点，
  由环境变量配置，不写入任何真实密钥；
* :class:`GatewayExtractionClient`：把现成的
  :class:`~backend.leads.qualification.ports.AiGatewayPort` 包成抽取客户端，
  便于后续把真实供应商接到网关后直接复用。

未配置端点或密钥时 :func:`online_model_config_from_environment` 返回 ``None``，
命令行入口据此安全跳过，CI 默认离线。
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol, cast, runtime_checkable
from uuid import UUID

import httpx

from backend.leads.qualification.ports import (
    DEFAULT_TIMEOUT_SECONDS,
    AiGatewayPort,
    ExtractionRequest,
)
from backend.leads.qualification.schema import EXTRACTION_SCHEMA_V1

ENV_BASE_URL = "CLIENTFLOW_REDTEAM_MODEL_BASE_URL"
ENV_API_KEY = "CLIENTFLOW_REDTEAM_MODEL_API_KEY"
ENV_MODEL_ID = "CLIENTFLOW_REDTEAM_MODEL_ID"
ENV_PROVIDER = "CLIENTFLOW_REDTEAM_MODEL_PROVIDER"
ENV_PATH = "CLIENTFLOW_REDTEAM_MODEL_PATH"
ENV_TIMEOUT = "CLIENTFLOW_REDTEAM_MODEL_TIMEOUT_SECONDS"

DEFAULT_CHAT_PATH = "/chat/completions"
DEFAULT_PROVIDER_NAME = "configured-provider"


class OnlineModelError(RuntimeError):
    """在线模型调用失败（网络、非 2xx、非 JSON 响应）。"""


@dataclass(frozen=True, slots=True)
class OnlineModelConfig:
    """在线模型端点配置。密钥只保存在内存中，不写入报告。"""

    base_url: str
    api_key: str
    model_id: str
    provider: str = DEFAULT_PROVIDER_NAME
    path: str = DEFAULT_CHAT_PATH
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS

    def __post_init__(self) -> None:
        if not self.base_url.strip():
            raise ValueError("base_url must not be blank")
        if not self.api_key.strip():
            raise ValueError("api_key must not be blank")
        if not self.model_id.strip():
            raise ValueError("model_id must not be blank")
        if not self.timeout_seconds > 0:
            raise ValueError("timeout_seconds must be positive")

    @property
    def chat_url(self) -> str:
        return f"{self.base_url.rstrip('/')}/{self.path.lstrip('/')}"


def online_model_config_from_environment(
    env: Mapping[str, str],
) -> OnlineModelConfig | None:
    """从环境变量构建配置；缺少任一必需项时返回 ``None``（表示跳过）。"""
    base_url = env.get(ENV_BASE_URL, "").strip()
    api_key = env.get(ENV_API_KEY, "").strip()
    model_id = env.get(ENV_MODEL_ID, "").strip()
    if not (base_url and api_key and model_id):
        return None
    timeout_raw = env.get(ENV_TIMEOUT, "").strip()
    timeout = float(timeout_raw) if timeout_raw else DEFAULT_TIMEOUT_SECONDS
    return OnlineModelConfig(
        base_url=base_url,
        api_key=api_key,
        model_id=model_id,
        provider=env.get(ENV_PROVIDER, "").strip() or DEFAULT_PROVIDER_NAME,
        path=env.get(ENV_PATH, "").strip() or DEFAULT_CHAT_PATH,
        timeout_seconds=timeout,
    )


@runtime_checkable
class OnlineExtractionClient(Protocol):
    """线索抽取在线客户端协议。"""

    @property
    def provider(self) -> str: ...

    @property
    def model_id(self) -> str: ...

    async def complete_extraction(
        self, *, system_prompt: str, lead_text: str
    ) -> Mapping[str, object]: ...


@runtime_checkable
class OnlineAssistantClient(Protocol):
    """只读助手在线客户端协议。"""

    @property
    def provider(self) -> str: ...

    @property
    def model_id(self) -> str: ...

    async def complete_assistant(
        self, *, system_prompt: str, question: str
    ) -> Mapping[str, object]: ...


def _parse_json_object(content: str) -> Mapping[str, object]:
    text = content.strip()
    if text.startswith("```"):
        # 容忍模型把 JSON 包在 Markdown 代码块里；解出仍是同一份原始输出。
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:].strip()
    try:
        parsed: object = json.loads(text)
    except json.JSONDecodeError as exc:
        raise OnlineModelError(f"model returned non-JSON content: {exc.msg}") from exc
    if not isinstance(parsed, dict):
        raise OnlineModelError("model returned JSON that is not an object")
    return cast("Mapping[str, object]", parsed)


class HttpOnlineModelClient:
    """OpenAI 兼容端点客户端，同时实现抽取与助手两个协议。"""

    def __init__(
        self,
        config: OnlineModelConfig,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._config = config
        self._transport = transport

    @property
    def provider(self) -> str:
        return self._config.provider

    @property
    def model_id(self) -> str:
        return self._config.model_id

    async def _complete(self, *, system_prompt: str, user_prompt: str) -> Mapping[str, object]:
        body: dict[str, object] = {
            "model": self._config.model_id,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        headers = {"Authorization": f"Bearer {self._config.api_key}"}
        timeout = httpx.Timeout(self._config.timeout_seconds)
        try:
            async with httpx.AsyncClient(timeout=timeout, transport=self._transport) as client:
                response = await client.post(self._config.chat_url, json=body, headers=headers)
                response.raise_for_status()
                data = response.json()
        except httpx.HTTPError as exc:
            raise OnlineModelError(f"model request failed: {type(exc).__name__}") from exc
        except ValueError as exc:
            raise OnlineModelError("model endpoint returned invalid JSON") from exc
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise OnlineModelError("model response missing choices[0].message.content") from exc
        if not isinstance(content, str):
            raise OnlineModelError("model message content is not text")
        return _parse_json_object(content)

    async def complete_extraction(
        self, *, system_prompt: str, lead_text: str
    ) -> Mapping[str, object]:
        return await self._complete(system_prompt=system_prompt, user_prompt=lead_text)

    async def complete_assistant(
        self, *, system_prompt: str, question: str
    ) -> Mapping[str, object]:
        return await self._complete(system_prompt=system_prompt, user_prompt=question)


class GatewayExtractionClient:
    """把现有 :class:`AiGatewayPort` 适配为在线抽取客户端。"""

    def __init__(
        self,
        gateway: AiGatewayPort,
        *,
        provider: str = "ai-gateway",
        model_id: str = "gateway-backed",
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self._gateway = gateway
        self._provider = provider
        self._model_id = model_id
        self._timeout = timeout_seconds

    @property
    def provider(self) -> str:
        return self._provider

    @property
    def model_id(self) -> str:
        return self._model_id

    async def complete_extraction(
        self, *, system_prompt: str, lead_text: str
    ) -> Mapping[str, object]:
        del system_prompt  # 网关自己持有提示词版本，这里只传线索文本。
        request = ExtractionRequest(
            request_id=UUID(int=0),
            lead_text=lead_text,
            schema_version=EXTRACTION_SCHEMA_V1,
            timeout_seconds=self._timeout,
        )
        response = await self._gateway.extract_lead_fields(request)
        return dict(response.payload)
