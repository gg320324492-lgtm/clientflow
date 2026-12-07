# evals

CF-055 AI 评测资产：版本化合成数据集、确定性运行器与门槛报告。

```bash
uv run python -m evals.harness.cli \
  --dataset evals/datasets/cf055-smoke-v1/dataset.json \
  --gates evals/gates/cf055-gates-v1.json \
  --output /tmp/cf055-report.json
```

格式、指标定义、门槛语义与「指标为何不是恒真」见
[`docs/engineering/cf-055-ai-evaluation.md`](../docs/engineering/cf-055-ai-evaluation.md)。

- 只使用合成数据与 mock 网关，禁止真实供应商调用与真实客户数据。
- 报告是运行产物，写入 `evals/reports/` 时不会提交。
- 红队用例属于 CF-056，不在本目录实现。
