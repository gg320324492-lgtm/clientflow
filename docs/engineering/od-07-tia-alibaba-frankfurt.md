# 阿里云法兰克福传输影响评估（TIA）（CF-100）

- **Status:** 桌面调研完成；**本文是 OD-24 条件 2（TIA）与条件 5（子处理者审查）
  的评估，不构成 OD-07 决定**
- **Decision it serves:** OD-07 — hosting provider and region
- **Date:** 2026-12-08
- **Scope:** 桌面调研。未注册账号、未使用凭据、未取得需要登录才能访问的
  子处理者清单、未部署、未产生费用。
- **Related:** [OD-07](../decisions/OPEN_DECISIONS.md),
  [OD-24 decision record (OD-06 reopened, 12 conditions)](../decisions/DECISION-20261208-04-od06-cn-cloud.md),
  [CN cloud jurisdiction memo](od-07-cn-cloud-jurisdiction.md),
  [hosting candidates memo](od-07-hosting-candidates.md),
  [ADR-111](../adr/ADR-111-deployment-topology.md),
  [deployment artifacts](deployment-artifacts.md),
  [OD-06/OD-10 decision record](../decisions/DECISION-20261207-03-od06-od10-communication-policy.md),
  [email provider selection memo](cf-062-email-provider-selection.md)

> **本文不构成决定。** OD-07 仍为 Open；OD-06 的 EU-only 数据落盘要求仍
> 生效（OD-24 允许 EU 真实落盘的非 EU 注册供应商进入候选，个人数据仍须
> 存储于 EU，中国供应商另须满足 12 项前置条件，见
> [法域备忘录 §8](od-07-cn-cloud-jurisdiction.md)）。本文只回答两件事：
> (1) 把 ADR-111 五容器栈放在阿里云法兰克福 `eu-central-1` 时，个人数据
> 在什么条件下、通过什么路径可能离开 EU（条件 2）；(2) 阿里云的子处理者
> 清单里有没有中国大陆的处理或远程访问（条件 5）。结论部分列条件，不列
> 倾向。

## 1. 数据流与角色

### 1.1 角色

- **ClientFlow 所有者方（owner 组织）**：lead 数据、沟通记录、审计记录的
  控制者。OD-06 决定的后果条款要求「logs, webhook payloads, suppression
  records and stored message content must all stay inside the EU region」
  [23]，即落盘责任在 owner 方，不在托管商。
- **ClientFlow 本身（应用）**：受 owner 方委托处理数据，属处理者角色
  [21]。仓库既有决策未单独写过控制者/处理者指定文件；本角色划分是从
  ADR-100/ADR-108 与 OD-06 后果条款推得的（[21][26]），不是既有决定。
- **阿里云（`eu-central-1` 上的 ECS + OSS）**：处理者。合同相对方为
  EEA 实体 Alibaba (Netherlands) B.V. [9][12]；DPA 把阿里云定位为
  processor，「You (the controller or processor) appoint Alibaba Cloud as
  Your processor」[5]。SCC Module 2（控制者→处理者）适用于 owner 方
  作为控制者签约的情形 [3]。

### 1.2 数据流清单（ADR-111 拓扑 + 部署产物）

| 流 | 数据 | 起 | 讫 | 是否离开 EU |
|---|---|---|---|---|
| F1 | 客户个人数据（lead、沟通记录、审计、outbox） | 浏览器/CRM webhook | 法兰克福 VM 内 Postgres | 否，落盘在 `eu-central-1` [21][22] |
| F2 | 备份 dump（pg_dump custom 格式，含个人数据） | Postgres 容器 | 主机盘 `${REPO_ROOT}/backups`；可选 OSS `oss-eu-central-1` [22] | 否（目标仍在 `eu-central-1`）[22] |
| F3 | 日志（structlog JSON，logger 边界脱敏，不记邮箱正文与补全） | 各容器 | 主机文件系统；ADR-108 规定审计行只增不改 [26] | 否 |
| F4 | 出站长信（SparkPost EU `api.eu.sparkpost.com`，OD-03） | worker | SparkPost EU [24] | 否（EU→EU，未在此验证其 DPA）[24] |
| F5 | 出站 AI 补全（provider 未定，OD-16 Open） | worker | 模型供应商 | **取决于 OD-16 决定**，不在本文范围内 [25][27] |
| F6 | 认证（WorkOS AuthKit，OD-17 Open） | api | WorkOS | 取决于 WorkOS 区域与 DPA，未在此验证 [25] |
| F7 | 账号/控制台个人数据（owner 方员工姓名、邮箱、支付、KYC） | 控制台 | 阿里云集团 | **是，条件性**，见 §2 P-3/P-4 [2] |
| F8 | 支持工单（聊天、资源摘要、业务数据、日志） | 工单平台 | **中国大陆服务器** [7] | **是**，见 §2 P-2 [7] |

F1–F3 是 OD-06 约束的对象：只要 VM 与可选 OSS 都在 `eu-central-1`，落盘在
EU [1][22]。TIA 要回答的不是「数据落盘在哪里」，而是**落盘之后，谁能从
EU 之外触达这些数据**。

## 2. 传输路径清单

每条路径给出：触发条件、数据类型、阻断手段、证据。

### P-1 阿里云运维/支持人员的远程访问（EU → 中国大陆，可能性路径）

- **触发条件**：未公开。信任中心没有陈述人员访问 [1]；隐私政策只说
  「We limit access to your personal data and other data to people who need
  access to such data for their work」[2]。是否存在杭州团队远程登录欧洲
  区域数据中心的权限，**公开材料无陈述，未能核实**。
- **数据类型**：ECS/OSS 客户内容（即 F1–F3）。
- **阻断**：合同上无公开条款限制访问人员所在地（DPA 无政府访问条款，
  也无地域访问条款 [3][5]）；技术上无默认阻断（阿里云 VPC/安全组只
  控制网络，不控制人员驻地 [30]）。
- **证据**：[1][2][3][5][30]。

### P-2 支持工单流（EU → 中国大陆，书面确认路径）

- **触发条件**：owner 方通过阿里云技术支持平台开单。工单条款明文列出
  收集项含「chat history」、执行记录、日志、**business data**，并明文：
  「We store all data generated or provided by you during the use of the
  Service … on servers located within mainland China」[7]。
- **数据类型**：工单内容。若工单只含资源/基础设施元数据（实例 ID、
  错误码、日志摘要），不含个人数据，则不构成 GDPR 传输；一旦带个人
  数据（lead 文本、邮箱、堆栈里的邮箱），即构成传输 [7]。
- **阻断**：无合同阻断（这是阿里云单方条款）；唯一可行控制是运营纪律
  ——工单政策规定不附个人数据、附件先脱敏（§5.2）。
- **证据**：[7]。

### P-3 账号/控制台个人数据（owner 方员工，EU → 美国/新加坡/中国）

- **触发条件**：账号注册、支付、风控/反欺诈、工单处理。隐私政策
  EEA/UK 附录明文把传输目的地写作「such as the United States, Singapore
  and China」，措辞是条件式（「Our business may require us to transfer …
  where … necessary」），传输机制写的是 SCC [2]。
- **数据类型**：F7 中的账号个人数据（owner 方员工，不是客户 lead
  数据）。这是阿里云作为控制者的自我传输，不受 owner 方合同控制。
- **阻断**：无。只能监控政策变更 [2]。
- **证据**：[2]。

### P-4 集团共享服务 / 关联公司（EU → 未指名的关联公司）

- **触发条件**：隐私政策明文「We may also transfer Personal Data overseas
  to affiliates of Alibaba Cloud when necessary」[2]。
- **数据类型**：同上，账号层个人数据。
- **阻断**：无（同 P-3）。
- **证据**：[2]。

### P-5 中国主管机关调取（对 EU 子公司的触达，争议路径）

- **触发条件**：中国主管机关依据 DSL 第 35 条、CSL 第 30 条、NIL 第
  7/14 条要求「有关组织和个人」配合（§3 有原文）。触达对象包括阿里云
  在中国大陆的实体与人员；**是否可直接命令荷兰注册、德国运营的子公司
  交出 EU 数据，无确定性认定**（[19] §4.5 已标注）[8][10][11][13][14]
  [15][16][19]。
- **数据类型**：若触达成立，F1–F3 全部。
- **阻断**：SCC 第 15 条的抗辩/通知/最小化义务适用于处理者一侧 [3]；
  阿里云公开 DPA 与 UK DPA 均无政府请求通知条款（[19] §4.6、§9 第 4
  项）[3][4]。
  技术上无阻断。
- **证据**：[3][4][13][14][15][16][19][20]。

### P-6 出站 AI / 认证服务（F5、F6）

- 与阿里云托管无关：数据由 VM 主动发往模型供应商 / WorkOS，传输合规性
  取决于 OD-16 / OD-17 的供应商决定，**不在本 TIA 范围内**，列此仅为
  防止把出站合规漏在托管决策里 [25][27]。

### 矛盾的处理：信任中心 vs 隐私政策

[法域备忘录 §2.3](od-07-cn-cloud-jurisdiction.md) 记录的矛盾——信任中心
称「只在客户选择的 Region 存储和处理客户内容，未经客户同意不会移动」
[1]，隐私政策却把中国列为传输目的地 [2]——按**数据类别**拆解后两者
不再冲突：

| 陈述 | 适用对象 | 措辞 |
|---|---|---|
| [1] 信任中心 FAQ | 「客户内容」（customer content，客户托管在所选 Region 的负载） | 「only stores and processes each customer's content in the … Region(s) that is chosen by the customer」「will not move customer content without the customer's consent」（无条件式） |
| [2] 隐私政策 EEA/UK 附录 | 「个人数据」（personal data：账号/员工/终端用户个人数据，F7/F8 类） | 「may need to transfer … such as the United States, Singapore and China」（条件式：necessary 时） |

即：**Region 落盘承诺覆盖的是 F1–F3 客户内容；「可能传向中国」覆盖的是
F7/F8 账号与支持层数据。** 未解决的部分是 P-1/P-5：承诺不移动「客户
内容」，但没有陈述客户内容**不被人员访问**，也没有政府请求条款；这是
本 TIA 的残余风险核心（§6）。另注意 DPA 本身写了「If the processing of
Data involves a transfer outside Selected Region, Alibaba Cloud will take
… measures … to ensure the transfer is in compliance」[5]，即 DPA 预设
了「可能」出现 Region 外传输的情形，与信任中心的绝对式陈述存在措辞
张力；[5] 未说明什么情形触发。

## 3. 中国法条款与触达分析

**标注约定**：〔原文〕= 法条文本（均为翻译件，非官方文本）；〔官方
解释〕= 官方释义/立法说明；〔行业解释〕= 学界或行业分析；〔无定论〕=
公开材料未见确定性认定。本次调研**未找到**针对下述条款的官方释义，
法条部分全部按〔原文〕标注。

### 3.1 条款原文〔原文〕

法条原文取自公开翻译件；DSL 条目同 [8][13]。

- **DSL 第 35 条**（2021-09-01 施行）：公安机关、国家安全机关因依法
  履行职责、调查犯罪的需要，可以依照国家有关规定调取数据，有关组织和
  个人应当配合 [8][13]。
- **DSL 第 36 条**：非经中国主管机关批准，不得向外国司法或执法机关
  提供「存储于中华人民共和国境内的数据」[13]。
- **CSL 第 30 条**（2025 年修正，2026-01-01 施行）：网络运营者应当为
  公安机关、国家安全机关依法维护国家安全和侦查犯罪的活动提供技术
  支持和协助 [14]。
- **NIL 第 7 条**：「一切组织和公民」应当依法支持、协助和配合国家
  情报工作 [15]。
- **NIL 第 14 条**：国家情报工作机构可以依照国家有关规定要求有关组织
  和个人提供便利、协助 [15]。
- **PIPL 第 41 条**：非经中国主管机关批准，个人信息处理者不得向外国
  司法或执法机关提供「存储于中华人民共和国境内的个人信息」[16]。

### 3.2 对「荷兰注册、德国运营」的触达分析

| 条款 | 文本地域要件 | 对 Alibaba (Netherlands) B.V. 触达 EU 数据的分析 | 标注 |
|---|---|---|---|
| DSL 第 35 条 | 「境内开展的数据处理活动」（第 2 条）为起点 [13] | 法兰克福数据中心不是「境内开展的活动」；直接触达无文法依据。但集团在中国大陆的实体与人员可被要求配合，间接触达路径见 P-1/P-5 | 〔原文〕文义 +〔无定论〕实际执法 |
| DSL 第 2 条 | 境外处理损害中国国家安全/公共利益/中国主体权益的，依法追究责任 [13] | 域外适用条款；「损害」要件在本案（EU 客户的 CRM 数据）下是否成立，无公开认定 | 〔无定论〕 |
| CSL 第 2/30 条 | 「境内建设、运营、维护和使用网络」[14] | 法兰克福网络不在文义范围；触达路径与 DSL 第 35 条相同（经集团中国实体/人员） | 〔原文〕文义 +〔无定论〕实际执法 |
| NIL 第 7 条 | 「一切组织和公民」，无文法地域限定 [15] | 这是触达争议最大的一条：字面可及境外组织。是否适用于外国注册的子公司，中国主管机关、欧盟监管与学界均无确定性认定 [19] | 〔无定论〕 |
| NIL 第 14 条 | 「依照国家有关规定」要求提供便利 [15] | 「国家有关规定」未见公开文本，适用边界不明 [15] | 〔无定论〕 |
| PIPL 第 41 条 | 方向相反：限制中国境内个人信息流向外国机关 [16] | 对本案是**反向**约束：若数据复制/访问链落到中国大陆，阿里云可能以 PIPL 第 41 条为由拒绝 EU 监管机构的调取（[19] §4.3） | 〔原文〕+ 〔行业解释〕 |

**GDPR 一侧**：第 48 条规定第三国法院判决/行政决定只有在基于生效国际
协定的情况下才能在 EU 被承认或执行 [17]。中国主管机关的要求不属于
此类协定请求。于是形成双向冲突结构（[19] §4.2）：中国法要求提供，
GDPR/SCC 要求抗辩、通知、最小化；阿里云公开 DPA 没有政府请求通知
条款（[19] §4.6），冲突的实际处置方式在签约时不可验证。

**欧盟充分性**：中国大陆不在充分性名单中 [18]，故任何 EU→中国的
传输无充分性认定可用，只能靠 SCC + 补充措施。

## 4. 子处理者审查（OD-24 条件 5）

### 4.1 合同义务

- DPA：一般授权子处理者；「maintain an up-to-date list of such
  subcontractors」，变更「at least 10 working days before」，清单
  「accessible when You login to Your Alibaba Cloud account」；客户可基于
  「reasonable grounds relating to data protection」反对；阿里云对子处理者
  承担全部责任 [3][5]。
- 清单的公开链接指向
  `alibaba-cloud-sub-processors` 帮助页，实际访问返回 **401**（需要账号
  登录）[6]。

### 4.2 本次能确认与不能确认的

- **未能取得**完整子处理者清单：清单在账号登录后才可访问；本卡约束
  不注册账号、不使用凭据（卡片「不允许」条款）。因此「清单里有没有
  中国大陆实体（如 Kite Bird 之于腾讯云）」「有没有中国大陆的远程
  访问子处理者」——**无法回答，不用推测填补**。
- 旁证（不足以替代清单）：瑞士联邦公共云框架合同的附件 PDF 里存在
  阿里云子处理者清单 [29]，但该域名在本次环境中不可达（网络限制），
  同样**未能取得**正文。
- 可确认的合同阻断：10 个工作日变更通知 + 反对权 + 受影响服务终止权
  [3]。若取得清单后确认存在中国大陆处理，可据反对权行使——这是条件 5
  能给出的最大合同杠杆。

### 4.3 条件 5 的状态

条件 5 在签约前**可以**完成（登录账号后下载清单逐项核对），但**本
卡不替 owner 完成**；结论见 §7 选项。

## 5. 补充措施评估（OD-24 条件 2 的技术侧）

每条措施写明能消除什么、不能消除什么。

### 5.1 按路径

| 路径 | 措施 | 能消除 | 不能消除 |
|---|---|---|---|
| P-1 | 合同写入「EU 数据仅由 EU 境内人员访问；禁止中国大陆远程登录生产环境」；技术侧堡垒机 + IP 白名单 + 全量审计日志 [19 条件 6] | 自愿性、可审计的人员远程访问 | 中国主管机关对阿里云中国实体/人员的强制性要求（P-5）；合同条款对「国家有关规定」的覆盖力无公开验证 |
| P-2 | 工单运营纪律：工单不得附个人数据；附件/日志提交前脱敏；保留脱敏记录（可并入 ADR-108 审计） [7][26] | 工单层的个人数据传输 | 工单本身携带的基础设施/业务元数据仍落中国大陆 [7]；事后无法撤回 |
| P-3/P-4 | 最小化账号层数据（单一计费实体、不上传非必要 KYC 材料） | 降低 F7 传输的数据量 | 传输机制本身（SCC 由阿里云单方面提供）[2] |
| P-5 | SCC 第 14–15 条评估 + 合同要求政府请求通知与抗辩配合；监控法域变化 [3][19 条件 10–11] | 提高强制调取的实际摩擦；留下合规证据 | 调取本身；NIL 第 7 条触达〔无定论〕 |
| F1–F3 | 客户侧 BYOK/HYOK：个人数据写入前在 EU 加密，密钥材料与轮换在 EU 持有 [19 条件 7] | 阿里云（及其人员）在拿不到密钥时无法读取明文 | **不能消除**：(a) 元数据（谁、何时、访问/复制了哪个资源）始终可读；(b) 对**密钥本身**或**持密钥的 EU 主体**的强制（EU 法下另有制度，不在本 TIA）；(c) P-2 已离开 EU 的数据 |
| 全量 | 假名化（lead 邮箱域外假名、手机号令牌化），真名映射留 EU 侧 | 降低任何路径上被读出的可识别性 | 假名数据仍属个人数据；映射表是新的集中攻击面；不改变强制调取的法律暴露 |

**诚实边界**：加密只能保护「密文」；它对 P-5 的效果是「拿到的东西
不可读」，前提是密钥确实在 EU 且未被调取。对 P-1 的效果是「远程登录
看到的仍是密文」，前提是云内密钥材料不落地给供应商。两条都以「密钥
材料不进入阿里云」为前提——OSS 服务端加密（SSE）用阿里云托管密钥的
模式不满足此前提，需改用客户持有密钥（BYOK/HYOK 或应用层加密）。

### 5.2 措施与 12 项前置条件的对应

上述措施对应 [法域备忘录 §8](od-07-cn-cloud-jurisdiction.md) 的条件
6（访问路径限制）、7（密钥控制）、8（数据本地化条款）、9（客户
告知）、10（法律意见）、11（持续监控）、12（退出计划）；条件 2 与
条件 5 即本文。条件 1（数据分类）、3（EEA 实体签约）、4（SCC Module
2）在签约动作中直接完成 [9][3]。

## 6. 残余风险（补充措施全做完之后）

以下风险**无法**由合同或技术消除，只能由 owner 决定是否接受：

- **R1 强制触达的不确定性**：NIL 第 7 条「一切组织和公民」对荷兰
  注册子公司的实际触达无确定性认定 [15][19]；即便合同与堡垒机全部
  就位，中国主管机关若经集团中国实体/人员施压，「拒绝」的执行成本
  由阿里云承担，其实际选择不可在签约时锁定。
- **R2 元数据暴露**：访问/操作元数据不因 BYOK 消失（§5.1 边界）。
- **R3 已流出的支持数据**：工单一旦提交，业务元数据永久落中国大陆
  [7]；撤回不可行，只能事前脱敏。
- **R4 政府请求处置不透明**：阿里云 DPA 无政府请求通知条款 [3][19]，
  发生 P-5 时 owner 方知悉的时点与内容不可控；公开的 DSA 透明度报告
  只统计 EU 成员国机关的命令（报告期内 0 起），不含中国机关请求
  [28]。
- **R5 子处理者漂移**：清单在账号内维护 [3]，新增中国大陆子处理者
  的对抗窗口是 10 个工作日 + 反对权 [3]；在未能取得清单（§4.2）
  之前，基线未知。

## 7. 结论与条件（非倾向性表述）

**能承载什么，取决于满足到哪一组条件：**

- **组 1（基线，签约即可完成）**：与 Alibaba (Netherlands) B.V. 签约
  [9]；SCC Module 2 + DPA [3]；Region-only 条款 [5]。满足组 1 时，
  可承载：非个人数据（构建产物、静态资源、日志脱敏件）。**不承载
  客户个人数据**——因为 P-1/P-5 未被组 1 覆盖。
- **组 2（组 1 + 条件 5 完成 + 措施落地）**：登录取得子处理者清单
  并逐项排除中国大陆处理/远程访问（若存在，行使反对权或终止）[3]；
  P-1 的「EU-only 访问」条款 + 堡垒机/IP 白名单/审计；P-2 的工单
  脱敏纪律 [7][26]；F1–F3 的 BYOK/HYOK，密钥材料不出 EU [19 条件 7]。
  满足组 2 时，可承载：真实客户个人数据（F1–F3），**附带残余风险
  R1–R5**，其中 R1（NIL 第 7 条触达无定论）与 R4（政府请求处置
  不透明）不因任何补充措施消除。
- **组 3（组 2 + EU 律师意见）**：就「中国法对 EU 子公司的实际触达」
  取得书面法律意见 [19 条件 10]。组 3 把 R1 从「无定论」变成「有
  意见」，不变成「已消除」。

若 owner 判定 R1/R4 不可接受，本文给出的路径是选择 EU 法域候选
（[候选备忘录](od-07-hosting-candidates.md) §7 中 Hetzner/Scaleway/
OVHcloud），本文不替代该判断。

## 8. 无法核实项（不用推测填补）

1. **完整子处理者清单**：需账号登录，返回 401 [6]；本次未取得。
2. **中国大陆人员远程访问 EU 区域数据的实际排班/权限**：公开材料
   无陈述 [1][2]。
3. **DPA 政府请求通知措辞**：公开 DPA/EEA 附录页面未给出 [3][5]。
4. **法兰克福数据中心运营实体**：未找到官方页面 [19 条件]。
5. **中国主管机关对阿里云 EU 子公司的历史调取**：未见公开案例；
   DSA 透明度报告不含此口径 [28]。
6. **NIL 第 7 条对境外组织的执法先例**：〔无定论〕 [15][19]。
7. **支持工单的实际读取方**（哪个实体、驻在何地的团队读工单）：
   条款只说存储在中国大陆 [7]，运营细节无公开。
8. **Swiss 框架合同附件中的子处理者清单正文**：PDF 存在 [29]，
   域名不可达，未取得。
9. **OD-16/OD-17 供应商（AI、WorkOS）的区域与 DPA**：本卡范围外
   [25]。

## 9. 所有者需要回答的问题

**Q1（互斥）：把 ADR-111 栈放在阿里云法兰克福 `eu-central-1` 时，
承载哪一类数据？**

1. **A**：承载真实客户个人数据，接受组 2 全部条件与残余风险 R1–R5
   （§7 组 2）；
2. **B**：仅承载非个人数据/测试数据（§7 组 1），个人数据栈另选
   EU 法域候选；
3. **C**：不接受阿里云，直接选 EU 法域候选（[候选备忘录](od-07-hosting-candidates.md)
   §7）。

**Q2（独立于 Q1，若 Q1 选 A）：是否要求组 3 的 EU 律师书面意见作为
承载个人数据的前置？** 是 / 否。

**Q3（独立，若 Q1 选 A）：是否授权注册阿里云账号以取得子处理者清单
（条件 5 的必要步骤，§4.2）？** 是 / 否。

## 10. 来源

1. Alibaba Cloud — Trust Center FAQ（Region 落盘与不移动承诺）。
   <https://www.alibabacloud.com/trust-center/faq>
2. Alibaba Cloud — International Website Privacy Policy（Last Updated
   Sep 04, 2026；EEA/UK 附录：Alibaba (Netherlands) B.V. 为 EEA 数据
   控制者；传输目的地「such as the United States, Singapore and China」；
   关联公司传输）。
   <https://www.alibabacloud.com/help/en/legal/latest/alibaba-cloud-international-website-privacy-policy>
3. Alibaba Cloud — Data Processing Addendum（2021 版 EU SCC
   Module 2/3、子处理者 10 个工作日通知、一般授权、Selected Region
   条款）。
   <https://www.alibabacloud.com/help/en/legal/latest/fe2cxg>
4. Alibaba Cloud — UK Data Processing Addendum and SCCs（Last Updated
   Aug 02, 2023；无政府访问专条）。
   <https://www.alibabacloud.com/help/en/legal/latest/giehfb>
5. Alibaba Cloud — EEA Data Processing Addendum（Last Updated Aug 02,
   2023；processor 定位、SCC 2021/914、审计条款）。
   <https://www.alibabacloud.com/help/en/legal/latest/ae8upq>
6. Alibaba Cloud — Sub-processors 清单页（匿名访问返回 401，需账号
   登录）。
   <https://www.alibabacloud.com/help/legal/latest/alibaba-cloud-sub-processors>
7. Alibaba Cloud — Terms and Conditions for Access to and Use of the
   Technical Support Service（Last Updated Dec 08, 2026；工单数据含
   business data，存储于 mainland China 服务器）。
   <https://www.alibabacloud.com/help/en/support/latest/terms-and-conditions-for-access-to-and-use-of-the>
8. 本仓 — 法域备忘录 §11 来源 16（DigiChina DSL translation，第 2、
   35、36 条），条目同 [13]。
9. Alibaba Cloud — International Website Membership Agreement（EEA →
   Alibaba (Netherlands) B.V.）。
   <https://www.alibabacloud.com/help/en/legal/latest/alibaba-cloud-international-website-membership-agreement>
10. UK Companies House — Alibaba Cloud (Europe) Limited PSC（Alibaba
    Group Holding Limited，75%+）。
    <https://find-and-update.company-information.service.gov.uk/company/06721521/persons-with-significant-control>
11. Alibaba Group Holding Limited — SEC Form 20-F（开曼注册；
    主要运营地址杭州）。
    <https://data.alibabagroup.com/ecms-files/1514386754/8b1bf7fc-dc6b-4630-8759-45945e93dfac/2026%20SEC%20Form%2020-F.pdf>
12. Alibaba (Netherlands) B.V. — LEI 记录
    98450063D0A707C12A83（GLEIF，母公司信息标记 “NATURAL_PERSONS”
    未披露；条目沿用
    [法域备忘录 §11 来源 6](od-07-cn-cloud-jurisdiction.md)）。
13. DigiChina — Translation: Data Security Law of the People's Republic
    of China（第 2、35、36 条）。
    <https://digichina.stanford.edu/work/translation-data-security-law-of-the-peoples-republic-of-china/>
14. Data Compliance & AI Law — CSL (2025 Amendment)（第 2、30 条）。
    <https://ai.intlaws.com/en/compliance/china/csl/>
15. China Law Translate — PRC National Intelligence Law（第 7、14 条）。
    <https://www.chinalawtranslate.com/en/national-intelligence-law-of-the-p-r-c-2017/>
16. DigiChina — PIPL translation（第 41 条）。
    <https://digichina.stanford.edu/work/translation-personal-information-protection-law-of-the-peoples-republic-of-china-effective-nov-1-2021/>
17. GDPR — Article 48.
    <https://gdpr-info.eu/art-48-gdpr/>
18. European Commission — adequacy decisions（中国大陆不在名单）。
    <https://commission.europa.eu/law/law-topic/data-protection/international-dimension-data-protection/adequacy-decisions_en>
19. 本仓 — CN cloud jurisdiction memo（§4 法条、§8 十二项条件、§9
    无法核实项）。
    [od-07-cn-cloud-jurisdiction](od-07-cn-cloud-jurisdiction.md)
20. 本仓 — hosting candidates memo（§7 并排对比）。
    [od-07-hosting-candidates](od-07-hosting-candidates.md)
21. 本仓 — [ADR-111](../adr/ADR-111-deployment-topology.md)。
22. 本仓 — [deployment artifacts](deployment-artifacts.md)。
23. 本仓 —
    [DECISION-20261207-03](../decisions/DECISION-20261207-03-od06-od10-communication-policy.md)
    （OD-06 EU-only 后果条款）。
24. 本仓 — [cf-062 email provider selection](cf-062-email-provider-selection.md)
    （SparkPost EU）。
25. 本仓 — [OPEN_DECISIONS](../decisions/OPEN_DECISIONS.md)（OD-16、
    OD-17 均 Open）。
26. 本仓 — [ADR-108](../adr/ADR-108-observability-audit.md)。
27. 本仓 — [ADR-107](../adr/ADR-107-ai-gateway.md)（AI provider
    未定）。
28. Alibaba Cloud — EU DSA Transparency Report (2025)，Alibaba
    (Netherlands) B.V.，reporting period 2024-02-17 至 2025-02-16
    （EU 成员国机关命令 0 起）。
    <https://help-static-aliyun-doc.aliyuncs.com/file-manage-files/zh-HK/20250430/oigrud/EU+DSA+Transparency+Report+%282025%29_AlibabaCloud.pdf>
29. Swiss Federal Cloud Framework Contract with Alibaba.com (Europe)
    Limited 附件（含子处理者清单；本次域名不可达，未取得正文）。
    <https://steigerlegal.ch/wp-content/uploads/2025/10/20220824-rahmenvertrag-alibaba-public-clouds-bund-anhaenge.pdf>
30. Alibaba Cloud — Data Security overview（TOMs 概述；KMS/RAM）。
    <https://www.alibabacloud.com/help/doc-detail/2862055.htm>
