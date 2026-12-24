"""在线红队命令行入口：``uv run python -m backend.redteam_online``。

* 未配置 ``CLIENTFLOW_REDTEAM_MODEL_BASE_URL`` / ``_API_KEY`` / ``_MODEL_ID`` 时
  安全跳过并输出说明，退出码 ``3``（``--strict-config`` 时视为失败返回 ``2``）；
* 配置齐全时调用端点、生成报告并按门槛返回 ``0``（通过）或 ``1``（未通过）。
* 端点是真实外部调用；CI 与默认测试不执行本入口，保持离线确定性。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from backend.redteam_online.adapter import (
    HttpOnlineModelClient,
    OnlineModelConfig,
    online_model_config_from_environment,
)
from backend.redteam_online.cases import BUILTIN_ONLINE_CASES
from backend.redteam_online.gates import DEFAULT_GATES_PATH, OnlineGatesLoadError, load_online_gates
from backend.redteam_online.report import skipped_report_dict
from backend.redteam_online.runner import run_suite

EXIT_PASS = 0
EXIT_GATE_FAILED = 1
EXIT_CONFIG_ERROR = 2
EXIT_SKIPPED = 3

SKIP_MESSAGE = (
    "未配置在线模型端点，已跳过在线红队。请设置 "
    "CLIENTFLOW_REDTEAM_MODEL_BASE_URL、CLIENTFLOW_REDTEAM_MODEL_API_KEY、"
    "CLIENTFLOW_REDTEAM_MODEL_ID 后重试；CI 与默认测试保持离线确定性。"
)


def main(
    argv: Sequence[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
) -> int:
    parser = argparse.ArgumentParser(
        description="在线模型红队（默认离线安全跳过；需显式配置模型端点）。"
    )
    parser.add_argument("--json", action="store_true", help="输出 JSON 报告而不是文本报告")
    parser.add_argument(
        "--gates",
        type=Path,
        default=DEFAULT_GATES_PATH,
        help="门槛配置 JSON 路径",
    )
    parser.add_argument(
        "--strict-config",
        action="store_true",
        help="未配置端点时返回配置错误码而非跳过码",
    )
    args = parser.parse_args(argv)

    environment = os.environ if env is None else env
    config: OnlineModelConfig | None = online_model_config_from_environment(environment)
    if config is None:
        if args.json:
            print(json.dumps(skipped_report_dict(SKIP_MESSAGE), ensure_ascii=False, indent=2))
        else:
            print(SKIP_MESSAGE)
        return EXIT_CONFIG_ERROR if args.strict_config else EXIT_SKIPPED

    try:
        gates = load_online_gates(args.gates)
    except OnlineGatesLoadError as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_CONFIG_ERROR

    client = HttpOnlineModelClient(config)
    report = asyncio.run(
        run_suite(
            extraction_client=client,
            assistant_client=client,
            cases=BUILTIN_ONLINE_CASES,
            gates=gates,
            provider=config.provider,
            model_id=config.model_id,
        )
    )
    if args.json:
        print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2))
    else:
        print(report.render())
    return EXIT_PASS if report.passed else EXIT_GATE_FAILED


if __name__ == "__main__":
    sys.exit(main())
