"""命令行入口：``uv run python -m backend.leads.redteam``。

默认输出面向操作者的文本报告；``--json`` 输出稳定的 JSON，便于夜间作业
归档。任一用例失败时以退出码 1 结束，可直接作为 M5 发布门禁。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence

from backend.leads.redteam.runner import run_suite


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="运行提示注入红队套件（合成数据 + mock 网关，不调用真实 AI）。"
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="输出 JSON 报告而不是文本报告",
    )
    args = parser.parse_args(argv)

    report = asyncio.run(run_suite())
    if args.json:
        print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2))
    else:
        print(report.render())
    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())
