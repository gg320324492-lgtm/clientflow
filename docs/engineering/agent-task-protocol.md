# Agent Task Protocol — Task Cards and Task Types

- **Status:** Active — owner-requested rule, applies from 2026-12-06 onward
- **Owner:** Project owner
- **Applies to:** all project development work, including every subtask and every task dimension
- **Scope note:** the rule itself is **project-agnostic**. This document records its application to ClientFlow; a standalone generic version is kept by the owner.
- **Related:** [CONTRIBUTING.md](../../CONTRIBUTING.md) · [Repository structure](repository-structure.md) · [Roadmap](../plans/roadmap.md)

## 1. Roles

| Role | Who | Responsibility |
|---|---|---|
| **Main window** | The primary Claude Code session | Decompose work, propose task cards, review evidence, integrate results, maintain the plan, answer the owner. **Does not perform product-development work directly.** |
| **Task agent** | A sub-agent session started from a task card by the owner | Execute exactly one card: one task type, one outcome. Report evidence. |
| **Owner** | Project owner | Starts cards, approves gates, accepts evidence. |

## 2. The rule

1. **Every development task is proposed as a task card**, using the session/task-card mechanism (the owner's term: *on initiate*). This includes subtasks and separate dimensions of a larger effort.
2. **The owner starts the card.** The main window proposes; it does not self-start development work.
3. **Every card begins with a Chinese task-type header**, on the first line:

   ```markdown
   ## 任务类型：代码开发
   ```

   A qualifier may follow in parentheses to make the card clear, e.g. `## 任务类型：代码开发（数据库）`.

4. **One card = one primary task type + one outcome.** If work mixes types, split it into separate cards (e.g., a UI card and a backend card). Do not hide a second dimension inside one card.
5. **Card titles use `中文类型 — CF-NNN — 中文简短产出`**, e.g. `代码开发 — CF-010 — 租户/成员数据模型`. Always use one of the four primary Chinese types: **代码开发 / UI 设计 / 审查 / 只读**.
6. **Manual start only — the owner's click is the start authorization.** The owner must click **Start** on each card. Once the card system reports that the owner started that card, the main window may dispatch the task brief to the started window. The main window must never auto-start or use a start-now path; batch or chained auto-start is prohibited.
7. **Parallel work may be proposed in parallel.** When tasks are independent, the main window may propose several cards at once instead of one at a time. Independence means: no dependency on another card's result, no overlapping files, no shared migration or serialization point. Each card still requires its own manual click.

### 2.1 Start gate

- A card is a **proposal**, not an execution. Proposing it changes nothing in the repository.
- The main window presents the card(s) and **waits**. When a card finishes, it does not start the next one; it proposes the next card (or the remaining independent cards) and waits again.
- If the owner does not start a card, it stays pending. The main window may remind only when the owner asks; it never starts the card itself.
- **The Start click is the consent signal.** A card-system notification that the owner clicked Start (including `The user started your proposal task ...`) is explicit authorization to dispatch the task brief to that started window. No additional "启动" message is required.
- If a session opens without explicit confirmation, **stop it immediately** and report. If it made no file changes, leave it idle/archived for the owner's decision.
- Choosing "Do it here" is also an explicit owner start action; the brief may be dispatched to the main window.
- No background, timed or reminder-driven start is permitted.
- **Batch proposal is allowed; batch auto-start is not.** Several cards may be visible at once, but each one starts only by its own click and confirmation.

## 3. Task types

There are **four primary types**. Every card declares exactly one, in Chinese, at its head and in its title.

| 主类型 | 可选英文代码 | 允许写入 | 不允许 | 典型产出 |
|---|---|---|---|---|
| **代码开发** | `CODE_DEVELOPMENT` | 后端/应用代码、迁移、测试、CI/基础设施、文档等实现产物（独立 worktree） | 产品范围变更、未批准的供应商/费用、真实数据、未批准的 CI 激活、生产部署 | 可合并的变更 + 测试/校验证据 + 报告 |
| **UI 设计** | `UI_DESIGN` | `apps/web` 页面、组件、样式、测试夹具（独立 worktree） | 后端领域逻辑、数据库 schema、未经 API 约定的契约变更 | 界面/组件 + 可访问性说明 |
| **审查** | `REVIEW` | **不允许修改**；经授权可评论 | 静默顺手修复 | 发现清单 + 严重度 + 结论 |
| **只读** | `READ_ONLY` | **不允许任何写入** | 修改文件、安装依赖、执行迁移、打印密钥 | 带命令和路径的证据报告 |

### 3.1 限定词（可选，写在括号里）

限定词用于说明卡片内容，不改变主类型和写入边界：

`后端` · `数据库` · `API` · `测试` · `CI 基础设施` · `文档` · `调研` · `数据评测` · `安全隐私` · `前端骨架` · `前端页面` · `可观测性` · `工作流` · `判定规则` · `复核路由` · `复核队列` · `AI 网关` · `线索抽取` · `数据集清单` · `CRM 写入` · `映射 API` · `时钟一致性` · `红队套件`

示例：

```text
代码开发（数据库） — CF-010 — 租户/成员数据模型
代码开发（CI 基础设施） — CF-121 — M1 工程脚手架与 Stage 0 CI
审查（安全） — CF-0xx — 审查权限改动
只读（调研） — CF-0xx — 调研邮件供应商能力
```

### 3.2 归类规则

- 会写入代码、测试、迁移、CI 或文档的 → **代码开发**。
- 会写入 UI 页面、组件或样式的 → **UI 设计**。
- 只读不写、产出为报告的 → **只读**。
- 审查代码/方案/风险、不得修改的 → **审查**。

如果一张卡需要两个主类型，拆成两张卡，关联同一个父 issue。

## 4. Required card template

```markdown
## 任务类型：<代码开发 | UI 设计 | 审查 | 只读>（可选限定词）

## 目标
一个明确产出，用业务/用户结果表述。

## 范围
允许修改的确切文件/目录；其余全部越界。

## 不允许
授权门禁、破坏性操作、供应商调用、真实数据、密钥。

## 完成定义
验收标准 + 必须提交的证据（实际运行的测试、命令、截图、报告）。

## 依赖与门禁
CF issue、待决事项（OD-xx）、前置任务卡、Phase 1 Exit 状态。

## 工作区
独立 worktree 或共享检出；基线分支；分支命名；提交策略。

## 报告要求
摘要、变更文件、命令与结果、风险、未决问题。
```

## 5. Authorization

- A card may never exceed the owner-approved authorization. M1 cards are authorized (Phase 1 Exit approved 2026-12-06); M2–M9 cards stay blocked behind their milestone gates.
- A card does not approve a vendor, a cost, a credential, a retention policy or a production deployment. Those remain owner decisions (`docs/decisions/OPEN_DECISIONS.md`).
- Read-only and review cards must not modify files, install dependencies, run migrations against shared databases, or print secrets.

## 6. Workspace and merge rules

- **代码开发** and **UI 设计** cards run in their **own git worktree** so their changes land on their own branch.
- **只读** and **审查** cards may share the main checkout.
- Sub-agents **do not merge** to `main`. The owner/main window reviews evidence and merges (or authorizes a PR merge).
- Two writers must never touch the same files in parallel; the main window sequences cards accordingly.
- Branch names follow `CONTRIBUTING.md` and carry the `CF-*` ID.

## 7. Main-window responsibilities

Even under this protocol, the main window still:

- answers the owner's questions and inspects the repository read-only to scope cards;
- writes or updates **tracking artifacts** (issue comments, indexes, decision registers) when that is bookkeeping rather than development;
- proposes follow-up cards and keeps the task list/roadmap current;
- **stops at the card and waits for the owner's manual Start click** — it never starts a card on its own; once the card system reports the owner's click, it dispatches the brief to that window;
- verifies sub-agent results against the diff and evidence before reporting success;
- never claims a card's outcome from its report alone.

## 8. When a card is not required

A card is not required for: a direct question, reading a file to answer, a one-line correction to a tracking artifact, or stopping a run. Everything that changes product code, schema, UI, CI, datasets or normative documentation during development goes through a card.

## 9. Current state

Phase 1 Exit is approved (2026-12-06) and M1 is authorized. Every M1 card is still subject to the **manual start gate**: the main window proposes (one or several independent cards), the owner clicks each card to start it. M1's issues form a dependency chain, so they are proposed sequentially; parallel cards become possible when a milestone contains genuinely independent work.