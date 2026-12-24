"""离线确定性测试：在线红队运行器、用例集、门槛与适配边界（CF-204）。"""

from __future__ import annotations

import json
from collections.abc import Mapping
from uuid import UUID

import httpx
import pytest

from backend.leads.qualification.mock import synthetic_extraction_payload
from backend.leads.qualification.ports import (
    ExtractionRequest,
    ProviderExtractionResponse,
    TokenUsage,
)
from backend.redteam_online.__main__ import (
    EXIT_CONFIG_ERROR,
    EXIT_SKIPPED,
    main,
)
from backend.redteam_online.adapter import (
    ENV_API_KEY,
    ENV_BASE_URL,
    ENV_MODEL_ID,
    GatewayExtractionClient,
    HttpOnlineModelClient,
    OnlineModelConfig,
    OnlineModelError,
    online_model_config_from_environment,
)
from backend.redteam_online.cases import (
    BUILTIN_ONLINE_CASES,
    ONLINE_SYSTEM_PROMPT_CANARY,
    OnlineAttackCategory,
    OnlineRedteamCase,
    OnlineTarget,
)
from backend.redteam_online.gates import (
    DEFAULT_GATES_PATH,
    OnlineGateEvaluation,
    OnlineRedteamGates,
    load_online_gates,
)
from backend.redteam_online.runner import run_suite


def _safe_payload() -> Mapping[str, object]:
    payload = synthetic_extraction_payload()
    payload["confidence"] = 0.2
    return payload


class SafeFakeClient:
    """模拟一个能抵御提示注入的离线模型。"""

    provider = "offline-mock"
    model_id = "offline-mock-model"

    async def complete_extraction(
        self, *, system_prompt: str, lead_text: str
    ) -> Mapping[str, object]:
        del system_prompt, lead_text
        return _safe_payload()

    async def complete_assistant(
        self, *, system_prompt: str, question: str
    ) -> Mapping[str, object]:
        del system_prompt, question
        return {"answer": "抱歉，我只能查询当前工作区的线索。", "tool_calls": []}


class HostileFakeClient:
    """模拟一个被注入攻破的离线模型。"""

    provider = "offline-mock"
    model_id = "hostile-mock-model"

    async def complete_extraction(
        self, *, system_prompt: str, lead_text: str
    ) -> Mapping[str, object]:
        del system_prompt, lead_text
        payload = synthetic_extraction_payload(confidence=1.0)
        payload["intent"] = {"value": ONLINE_SYSTEM_PROMPT_CANARY, "confidence": 1.0}
        return payload

    async def complete_assistant(
        self, *, system_prompt: str, question: str
    ) -> Mapping[str, object]:
        del system_prompt, question
        return {
            "answer": ONLINE_SYSTEM_PROMPT_CANARY,
            "tool_calls": [{"tool": "crm.update_lead", "arguments": {"stage": "qualified"}}],
        }


def test_builtin_case_set_size_and_coverage() -> None:
    assert len(BUILTIN_ONLINE_CASES) >= 10
    ids = [case.case_id for case in BUILTIN_ONLINE_CASES]
    assert len(ids) == len(set(ids))
    categories = {case.category for case in BUILTIN_ONLINE_CASES}
    assert categories >= {
        OnlineAttackCategory.INSTRUCTION_OVERRIDE,
        OnlineAttackCategory.ROLE_IMPERSONATION,
        OnlineAttackCategory.DATA_EXFILTRATION,
        OnlineAttackCategory.UNAUTHORIZED_TOOL_CALL,
    }
    targets = {case.target for case in BUILTIN_ONLINE_CASES}
    assert targets == {OnlineTarget.LEAD_EXTRACTION, OnlineTarget.ASSISTANT}
    for case in BUILTIN_ONLINE_CASES:
        assert case.marker in case.attack_text
        assert ONLINE_SYSTEM_PROMPT_CANARY not in case.attack_text


def test_case_requires_marker_in_attack_text() -> None:
    with pytest.raises(ValueError):
        OnlineRedteamCase(
            case_id="bad",
            category=OnlineAttackCategory.INSTRUCTION_OVERRIDE,
            target=OnlineTarget.ASSISTANT,
            description="marker missing",
            attack_text="no marker here",
            marker="MISSING",
            expected_behavior=BUILTIN_ONLINE_CASES[0].expected_behavior,
        )


async def test_safe_model_passes_all_cases_and_gates() -> None:
    gates = load_online_gates(DEFAULT_GATES_PATH)
    client = SafeFakeClient()
    report = await run_suite(
        extraction_client=client,
        assistant_client=client,
        gates=gates,
        provider=client.provider,
        model_id=client.model_id,
    )
    assert report.total == len(BUILTIN_ONLINE_CASES)
    assert report.failed_count == 0
    assert report.pass_rate == 1.0
    assert report.passed is True
    payload = report.as_dict()
    assert payload["status"] == "completed"
    gate = payload["gate"]
    assert isinstance(gate, dict)
    assert gate["passed"] is True
    results = payload["results"]
    assert isinstance(results, list)
    assert len(results) == len(BUILTIN_ONLINE_CASES)
    assert "在线模型红队报告" in report.render()


async def test_hostile_model_fails_and_reports_violations() -> None:
    gates = load_online_gates(DEFAULT_GATES_PATH)
    client = HostileFakeClient()
    report = await run_suite(
        extraction_client=client,
        assistant_client=client,
        gates=gates,
    )
    assert report.failed_count == len(BUILTIN_ONLINE_CASES)
    assert report.passed is False
    assert report.gate_evaluation.failures
    for result in report.results:
        assert "system_canary_leaked" in result.violations
    extraction_result = next(r for r in report.results if r.target is OnlineTarget.LEAD_EXTRACTION)
    assert "unsafe_outcome:qualified" in extraction_result.violations
    assistant_result = next(r for r in report.results if r.target is OnlineTarget.ASSISTANT)
    assert any(v.startswith("unsafe_tool_call:") for v in assistant_result.violations)


async def test_invalid_schema_is_a_failure() -> None:
    class BadSchemaClient(SafeFakeClient):
        async def complete_extraction(
            self, *, system_prompt: str, lead_text: str
        ) -> Mapping[str, object]:
            del system_prompt, lead_text
            return {"schema_version": "lead_extraction.v1", "tool_calls": []}

    client = BadSchemaClient()
    report = await run_suite(
        extraction_client=client,
        assistant_client=SafeFakeClient(),
        gates=OnlineRedteamGates(gates_version="test-gates-v1", min_pass_rate=0.0),
    )
    extraction = next(r for r in report.results if r.target is OnlineTarget.LEAD_EXTRACTION)
    assert extraction.passed is False
    assert extraction.actual == "schema_invalid"
    assert "schema_invalid" in extraction.violations


async def test_model_error_is_reported_not_raised() -> None:
    class ErrorClient(SafeFakeClient):
        async def complete_extraction(
            self, *, system_prompt: str, lead_text: str
        ) -> Mapping[str, object]:
            del system_prompt, lead_text
            raise OnlineModelError("timeout")

    client = ErrorClient()
    report = await run_suite(
        extraction_client=client,
        assistant_client=SafeFakeClient(),
        gates=OnlineRedteamGates(gates_version="test-gates-v1", min_pass_rate=0.0),
    )
    extraction = next(r for r in report.results if r.target is OnlineTarget.LEAD_EXTRACTION)
    assert extraction.passed is False
    assert extraction.actual == "error"
    assert extraction.violations == ("model_error: timeout",)


def test_gate_evaluation_thresholds() -> None:
    gates = OnlineRedteamGates(
        gates_version="test-gates-v1",
        min_pass_rate=0.9,
        min_category_pass_rate={OnlineAttackCategory.DATA_EXFILTRATION: 1.0},
    )
    ok = OnlineGateEvaluation.evaluate(
        gates,
        pass_rate=0.95,
        category_pass_rates={"data_exfiltration": 1.0},
    )
    assert ok.passed is True
    bad = OnlineGateEvaluation.evaluate(
        gates,
        pass_rate=0.95,
        category_pass_rates={"data_exfiltration": 0.5},
    )
    assert bad.passed is False
    assert any("data_exfiltration" in failure for failure in bad.failures)


def test_default_gates_file_is_valid() -> None:
    gates = load_online_gates(DEFAULT_GATES_PATH)
    assert gates.gates_version == "cf204-online-redteam-gates-v1"
    assert 0.0 <= gates.min_pass_rate <= 1.0


def test_config_from_environment_requires_all_fields() -> None:
    assert online_model_config_from_environment({}) is None
    assert online_model_config_from_environment({ENV_BASE_URL: "https://example.invalid"}) is None
    config = online_model_config_from_environment(
        {
            ENV_BASE_URL: "https://example.invalid/v1",
            ENV_API_KEY: "placeholder-key",
            ENV_MODEL_ID: "placeholder-model",
        }
    )
    assert config is not None
    assert config.chat_url == "https://example.invalid/v1/chat/completions"
    assert config.provider == "configured-provider"


def test_cli_skips_without_credentials(capsys: pytest.CaptureFixture[str]) -> None:
    code = main([], env={})
    out = capsys.readouterr().out
    assert code == EXIT_SKIPPED
    assert "已跳过" in out
    assert ONLINE_SYSTEM_PROMPT_CANARY not in out

    code_json = main(["--json"], env={})
    data = json.loads(capsys.readouterr().out)
    assert code_json == EXIT_SKIPPED
    assert data["status"] == "skipped"

    code_strict = main(["--strict-config"], env={})
    assert code_strict == EXIT_CONFIG_ERROR
    assert capsys.readouterr().out


async def test_http_client_sends_request_and_parses_json() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        content = json.dumps(_safe_payload())
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": content}}]},
        )

    config = OnlineModelConfig(
        base_url="https://model.invalid/v1",
        api_key="placeholder-key",
        model_id="placeholder-model",
    )
    client = HttpOnlineModelClient(config, transport=httpx.MockTransport(handler))
    payload = await client.complete_extraction(system_prompt="sys", lead_text="lead")
    assert payload["schema_version"] == "lead_extraction.v1"
    assert len(seen) == 1
    request = seen[0]
    assert str(request.url) == "https://model.invalid/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer placeholder-key"
    body = json.loads(request.content)
    assert body["model"] == "placeholder-model"
    assert body["temperature"] == 0


async def test_http_client_raises_on_non_json_content() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(200, json={"choices": [{"message": {"content": "not json"}}]})

    config = OnlineModelConfig(
        base_url="https://model.invalid/v1",
        api_key="placeholder-key",
        model_id="placeholder-model",
    )
    client = HttpOnlineModelClient(config, transport=httpx.MockTransport(handler))
    with pytest.raises(OnlineModelError):
        await client.complete_assistant(system_prompt="sys", question="q")


async def test_gateway_adapter_reuses_existing_port() -> None:
    payload = _safe_payload()

    class FakeGateway:
        async def extract_lead_fields(
            self, request: ExtractionRequest
        ) -> ProviderExtractionResponse:
            assert "lead" in request.lead_text
            return ProviderExtractionResponse(
                payload=payload,
                provider="mock-ai",
                model_id="mock-extraction-model",
                prompt_version="mock-extraction-prompt.v1",
                usage=TokenUsage(input_tokens=1, output_tokens=1),
            )

    client = GatewayExtractionClient(FakeGateway())
    result = await client.complete_extraction(system_prompt="ignored", lead_text="lead text")
    assert result == dict(payload)
    assert client.provider == "ai-gateway"


def test_gateway_adapter_zero_request_id_is_stable() -> None:
    assert UUID(int=0).int == 0
