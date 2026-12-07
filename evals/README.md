# evals

CF-055 / CF-117 AI 评测资产：版本化合成数据集、确定性运行器、门槛报告、
资产清单与指标口径目录。

```bash
# 运行评测并生成结构化报告
uv run python -m evals.harness.cli \
  --dataset evals/datasets/cf055-smoke-v1/dataset.json \
  --gates evals/gates/cf055-gates-v1.json \
  --output /tmp/cf055-report.json

# 校验资产清单、指标口径目录与门槛的一致性（CF-117）
uv run python -m evals.harness.verify \
  --dataset evals/datasets/cf055-smoke-v1/dataset.json \
  --manifest evals/datasets/cf055-smoke-v1/asset-manifest.json \
  --catalog evals/metrics/cf117-metric-catalog-v1.json \
  --gates evals/gates/cf055-gates-v1.json
```

格式、指标定义、门槛语义与「指标为何不是恒真」见
[`docs/engineering/cf-055-ai-evaluation.md`](../docs/engineering/cf-055-ai-evaluation.md)；
资产清单字段、机器可读指标口径与一致性校验见
[`docs/engineering/cf-117-ai-dataset-manifest.md`](../docs/engineering/cf-117-ai-dataset-manifest.md)。

- 只使用合成数据与 mock 网关，禁止真实供应商调用与真实客户数据。
- 报告是运行产物，写入 `evals/reports/` 时不会提交。
- 红队用例属于 CF-056，不在本目录实现。
