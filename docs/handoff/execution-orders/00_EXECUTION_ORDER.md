# ClientFlow — 开工执行单（必须按顺序执行）

**执行对象：** 用户自己的 Coding Agent  
**版本：** 1.0  
**日期：** 2026-12-06  
**当前阶段：** Phase 1 Final Review 后的工程准备  
**最终目标：** 完成 GitHub 建库、规范入库、任务体系、CF-001/002/003，提交 Phase 1 Exit 评审材料。

## 总体流程

```text
A. 读取本压缩包
   ↓
B. 检查/创建 GitHub 仓库 clientflow
   ↓
C. 导入 V0.2.1 规范 + 建立 README/docs/贡献规范
   ↓
D. 建立 Labels、Milestones、Issues、CF-ID 映射
   ↓
E. CF-001：只读仓库审计（禁止改产品代码）
   ↓
F. CF-002：基于审计证据提出技术栈与 ADR
   ↓
G. CF-003：提出 CI 基线计划
   ↓
H. 汇总证据，提交 Phase 1 Exit 建议
   ↓
STOP：等待用户明确批准
```

## Stage A — 读取与完整性核对

1. 阅读 `README_FIRST.md`、Master Prompt、Authorization Guardrails。
2. 阅读 V0.2.1 规范包全部文件。
3. 校验 `04_PRODUCT_SPECIFICATION/V0.2.1/SHA256SUMS.txt`。
4. 如发现缺文件、哈希不一致或规范冲突，先报告，不要自行改写规范。

**退出条件：** Agent 明确理解产品定位、规范版本和授权边界。

## Stage B — GitHub 仓库建立

1. 检查用户账号下是否已有 `clientflow` 仓库。
2. 如存在：先检查内容、默认分支和工作状态，禁止覆盖或重置。
3. 如不存在：创建名为 `clientflow` 的仓库。
4. 目标是作品集公开仓库；发布前必须完成 secret/privacy scan。若发现疑似凭证、客户数据、个人数据或私人机器路径，暂停公开推送并报告。
5. 不要擅自添加开源 License；License 是待决策项。
6. 初始化 `main` 分支和最小 README/docs 结构。
7. 将全部 V0.2.1 文件放到 `docs/specs/v0.2.1/`，保持文件名与内容不变。
8. 记录初始 commit SHA、仓库 URL、默认分支和仓库可见性。

**退出条件：** 仓库可访问，规范已提交，文件哈希与交付包一致。

## Stage C — 项目治理与 GitHub 看板

1. 按 `REPOSITORY_BOOTSTRAP_SPEC.md` 建立 labels、milestones、issue templates 和 PR template。
2. 从 V0.2.1 GitHub Backlog 导入所有定义的 CF-* issues。
3. 保留每个 issue 的原始 CF-ID、描述、验收标准、依赖和优先级。
4. 建立 `docs/engineering/issue-index.csv`，映射 CF-ID、GitHub issue number、URL、milestone、status。
5. M0 的 CF-001/002/003 标为当前可执行。
6. 所有产品实现任务先标记 `status:blocked`，阻塞原因写明：`Waiting for explicit Phase 1 Exit approval`。
7. 建立 Epic/issue 关系；若 GitHub 项目功能不可用，用 Markdown 索引替代，不要阻塞开工。

**退出条件：** 任务能从规范追溯到 GitHub issue，且未授权任务没有被误设为 Ready。

## Stage D — CF-001 Repository Audit（只读）

严格执行 `CF-001_REPOSITORY_AUDIT.md`。

- 只读检查。
- 不改源代码、依赖、锁文件、数据库 schema、CI workflow。
- 可运行安全的现有测试/构建命令，但不得执行会自动修改代码或环境的命令。
- 记录现状、复用点、缺口、风险和证据。
- 完成后确认 `git status` 与审计前一致；若工具生成临时文件，清理前先记录并确保不影响用户数据。

**退出条件：** `CF-001` 审计报告完成，证据可复核，零源代码改动。

## Stage E — CF-002 Stack and ADR Proposal

严格执行 `CF-002_STACK_AND_ADR_PROPOSAL.md`。

- 根据 CF-001 实际情况提出 Keep / Change / Defer。
- 对照规范中的候选架构，不要把候选技术栈当作已批准事实。
- 每项 ADR 都写明背景、候选方案、证据、取舍、风险、迁移成本和待批准决策。
- 不安装依赖、不迁移框架、不改现有架构。

**退出条件：** Stack Recommendation + ADR Proposal 提交，所有未决项清楚标记为 Proposed / Needs Owner Approval。

## Stage F — CF-003 CI Baseline Plan

严格执行 `CF-003_CI_BASELINE_PLAN.md`。

- 审计已有 CI。
- 提出 lint、format、type-check、unit/integration tests、build、migration validation、secret scan、dependency scan 的适用方案。
- 说明每个检查的触发条件、失败是否阻断 PR、缓存策略、权限最小化和成本。
- 可以提供 workflow YAML 草案作为文档附件，但当前不激活、不修改项目 CI，除非后续单独授权。

**退出条件：** CI Baseline Plan 与当前技术栈匹配，未凭空假设脚本或命令。

## Stage G — 最终交付与停止点

提交：
1. GitHub 仓库信息。
2. 规范导入与哈希验证报告。
3. GitHub labels/milestones/issues 统计和 issue-index.csv。
4. CF-001 Audit Report。
5. CF-002 Stack Recommendation + ADR proposals。
6. CF-003 CI Baseline Plan。
7. Open Decisions / Blockers。
8. Phase 1 Exit Recommendation。
9. 明确说明没有进行产品实现、生产部署、真实 CRM 写入或真实外发。

完成后停止。等待用户批准 Phase 1 Exit 和 M1 开发授权。

## 不允许的捷径

- 不得跳过 CF-001 直接选技术栈。
- 不得仅凭个人偏好推翻现有栈。
- 不得先搭一个大而空的前端壳子。
- 不得把 GoHighLevel、邮件服务、Auth Provider 当作已选定。
- 不得在没有稳定事件 ID 时把 Webhook 标为生产就绪。
- 不得把 Contact 去重等同于 Lead 合并。
- 不得把 AI 的分类结果当作通信许可。
- 不得把 Automation Pause 和 Emergency Outbound Pause 合并成一个开关。
