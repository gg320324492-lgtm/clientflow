# 国内云欧盟节点法域评估（CF-100）

- **Status:** 只读调研完成；**不构成决定，不重开 OD-06**
- **Decision it serves:** OD-07 — hosting provider and region
- **Date:** 2026-12-08
- **Scope:** 桌面调研。未注册任何账号、未使用任何凭据、未部署、未产生费用。
- **Related:** [OD-07](../decisions/OPEN_DECISIONS.md),
  [ADR-111](../adr/ADR-111-deployment-topology.md),
  [hosting candidates memo](od-07-hosting-candidates.md),
  [deployment artifacts](deployment-artifacts.md),
  [email provider selection memo](cf-062-email-provider-selection.md)

> **本文不构成决定。** OD-06 仍为 2026-12-07 批准的 **EU-only 数据落盘**，
> 本卡不改变其状态，也不把任何候选标为可选或不可选。本文只整理可核查的
> 事实、合同条件、法条文本和未解决项，供所有者判断是否需要重开 OD-06。
>
> **价格口径。** 除特别说明外，价格为 2026-12-08 抓取到的公开标价或第三方
> 价格聚合页，不含 VAT、公网流量、快照增长和运维时间。阿里云与腾讯云的
> 服务器价格来自第三方聚合页，不是控制台报价；下单前必须以控制台为准。
> 表中欧元数字按 `1 EUR ≈ 1.08 USD` 粗略折算，只用于同表比较。

## 1. 背景与边界

所有者问的是「国内的阿里云、腾讯云不行吗，只能开国外的吗」。
[现有 OD-07 备忘录](od-07-hosting-candidates.md) 覆盖了 Hetzner、Scaleway、
OVHcloud、Fly.io、Render，把 AWS/Azure/GCP 以「美国公司、CLOUD Act 评估
不可省略」为由排除，但从未评估中国云 [35]。本文件补上中国大陆云厂商的
欧盟节点事实。

本文评估阿里云与腾讯云两家；华为云未纳入本次评估，以优先保证前两家的
深度（卡片允许的可选项）。本文回答七组问题：欧盟节点在哪里、由谁签约、中国法与 GDPR 如何相遇、
合同工具是否可用、技术上能否跑 ADR-111 的五容器栈、与现有四家候选如何
并排比较、如果所有者想选还需要哪些前置条件。

本文**不做**的四件事：不重开 OD-06；不修改 OD-06/OD-07 的状态；
不建议任何候选；不把「法域风险」折算成一个分数。

## 2. 欧盟节点事实

### 2.1 阿里云

| 区域 | 区域 ID | 城市 | 是否 EU | 可用区 | 备注 |
|---|---|---|---|---|---|
| 德国（法兰克福） | `eu-central-1` | Frankfurt | **是** | 3 个（Zone A/B/C） | 本次评估的主节点 [1] |
| 英国（伦敦） | `eu-west-1` | London | **否** | 2 个（Zone A/B） | 英国不属于 EU；见 §4.4 [1] |
| 法国（巴黎） | `eu-west-2` | Paris | **是** | 2 个（Zone A/B） | 经典负载均衡在该区域仅支持四层 [1][27] |
| 荷兰（阿姆斯特丹） | `eu-west-3` | Amsterdam | **是** | 2 个（Zone A/B） | ECS 可用，但 OSS 无该区域端点，无法满足同区域对象存储 [1][2] |

阿里云的欧洲区域覆盖并不完全对称：**ECS 有阿姆斯特丹 `eu-west-3`，OSS
没有**。截至 2026-12-08，ECS 区域表列出法兰克福、伦敦、巴黎、阿姆斯特丹
四个欧洲区域 [1]；OSS 端点表只列出法兰克福、伦敦、巴黎三个 [2]。因此
阿姆斯特丹虽然可以开虚拟机，但无法同时取得同区域的 OSS 端点，不满足
ADR-111 备份路径所要求的「主机与对象存储位于同一 EU 区域」组合。

ECS 覆盖四个欧洲区域；OSS 只覆盖法兰克福、伦敦、巴黎三个。负载均衡在
四个区域均可用的公开记录本次只核实到法兰克福、伦敦、巴黎，巴黎的经典
负载均衡仅支持四层 [1][2][27]。OSS 的欧洲端点：
`oss-eu-central-1.aliyuncs.com`（法兰克福）、`oss-eu-west-1.aliyuncs.com`
（伦敦）、`oss-eu-west-2.aliyuncs.com`（巴黎）[2]。

### 2.2 腾讯云

| 区域 | 区域 ID | 城市 | 是否 EU | 可用区 | 备注 |
|---|---|---|---|---|---|
| 欧洲（法兰克福） | `eu-frankfurt` | Frankfurt | **是** | 3 个（`eu-frankfurt-1/2/3`） | 腾讯云公开文档中的唯一欧洲区域 [3] |

腾讯云当前公开的欧洲区域只有法兰克福一个，三个可用区 [3]。对象存储 COS
在同一区域提供端点 `cos.eu-frankfurt.myqcloud.com`，桶域名形如
`<BucketName-APPID>.cos.eu-frankfurt.myqcloud.com` [4]。负载均衡 CLB 在
法兰克福可用 [28]。

### 2.3 「落盘」与「路由/加速」的区分

两家的欧洲区域都是独立的数据中心区域，不是仅做路由或 CDN 加速的入口点：
ECS/CVM 与 OSS/COS 都按区域售卖；在双方都覆盖的区域内，对象存储端点
与虚拟机区域 ID 一致 [1][2][3][4]。阿里云的阿姆斯特丹是反例：ECS 有
`eu-west-3`，OSS 没有对应端点（见 §2.1）[1][2]。
阿里云在 Trust Center 中表述为「只在客户选择的 Region 存储和处理客户内容，
未经客户同意不会移动」[15]。腾讯云的 DPA 没有同等明确的区域落盘条款，
只通过 SCC 与子处理者清单处理跨境传输 [12]。

## 3. 签约主体与控制链

### 3.1 阿里云

| 客户账单地址 | 签约主体 | 公开信息 |
|---|---|---|
| EEA | **Alibaba (Netherlands) B.V.** | 阿姆斯特丹 Herengracht 448；LEI 98450063D0A707C12A83 [5][6] |
| 英国、瑞士及其他非 EEA 欧洲法域 | **Alibaba Cloud (Europe) Limited** | 英格兰公司，company no. 06721521，伦敦 Millbank Tower [5][7] |
| 美国 | Alibaba Cloud US LLC | 用于美国客户 [5] |
| 马来西亚 | Alibaba Cloud (Malaysia) Sdn. Bhd. | [5] |
| 其他 | Alibaba Cloud (Singapore) Private Limited | [5] |

控制链：

- Alibaba Cloud (Europe) Limited 的英国 Companies House 重大控制人登记为
  **Alibaba Group Holding Limited**，持股与表决权均为 75% 以上 [7]。
- Alibaba (Netherlands) B.V. 的 LEI 记录把直接与最终母公司标为
  “Parent Information Not Provided”，不披露理由为 “NATURAL_PERSONS” [6]。
  因此荷兰实体的直接股权链**未在公开 LEI 记录中披露**；只能确认其是阿里云
  国际站的 EEA 签约主体 [5]。
- 最终集团为 **Alibaba Group Holding Limited**，1999-06-28 在开曼群岛注册，
  主要经营地址在杭州 [8]。集团通过中国境内子公司和 VIE 运营主要业务 [8]。

### 3.2 腾讯云

| 客户账单地址 | 签约主体 | 公开信息 |
|---|---|---|
| EEA 与瑞士 | **Tencent Cloud Europe B.V.** | 阿姆斯特丹 Buitenveldertselaan 5，1082 VA；KvK 71482539；LEI 254900G2KBW2GMLYAS29 [9][10] |
| 北美 | Tencent Cloud LLC | [12] |
| 韩国 | Tencent Korea Yuhan Hoesa | [12] |
| 中国大陆以外其他地区 | Aceville Pte Ltd | [12] |

控制链：

- Tencent Cloud Europe B.V. 的 LEI 记录列明的最终母公司为
  **騰訊控股有限公司（Tencent Holdings Limited）**，LEI
  254900N4SLUMW4XUYY11；直接母公司标记为 “NON_PUBLIC” [10]。
- Tencent Holdings Limited 在开曼群岛注册，主要业务通过深圳的
  Tencent Computer 与 Tencent Technology 等中国境内实体开展 [11]。
- 腾讯云在法兰克福列出的基础设施子处理者是 **Kite Bird Germany GmbH**
  （法兰克福，HRB 111713），公开资料显示其为腾讯关联实体 [13]。
- 腾讯云欧洲合同的适用法是**英格兰与威尔士法**，不是荷兰法 [9]。

### 3.3 控制链事实的含义

两家的 EEA 合同相对方都是荷兰公司，但最终控制方都在开曼群岛注册、主要
经营实体在中国大陆 [8][11]。这意味着：

1. 合同相对方是 EU 实体，DPA/SCC 可以签在 EU 实体上 [5][9]；
2. 最终母公司受中国法约束，且中国法对「境外子公司」的域外效力存在争议
   （见 §4.5）；
3. 技术支持、运维、集团内共享服务是否从中国大陆访问 EU 数据，取决于
   具体服务与合同条款，而不是公司注册地本身 [6][12]。

## 4. 法域风险逐条对照

本节只列法条文本、适用条件与公开解释，不给等级结论。

### 4.1 中国法下向主管机关提供数据的条款

**《数据安全法》（DSL，2021-09-01 施行）**

- 第 2 条：本法适用于「在中华人民共和国境内开展的数据处理活动及其安全
  监管」；境外处理活动损害中国国家安全、公共利益或中国公民/组织合法权益的，
  依法追究法律责任 [16]。
- 第 35 条：公安机关、国家安全机关「因依法履行职责、调查犯罪的需要」，
  可以「依照国家有关规定」调取数据，有关组织和个人应当配合 [16]。
- 第 36 条：非经中国主管机关批准，境内组织和个人**不得**向外国司法或
  执法机关提供「存储于中华人民共和国境内的数据」[16]。

**《网络安全法》（CSL，2025 年修正，2026-01-01 施行）**

- 第 2 条：适用于「在中华人民共和国境内建设、运营、维护和使用网络」及
  网络安全监督管理 [17]。
- 第 30 条（2025 年修正前为第 28 条）：网络运营者应当「为公安机关、国家
  安全机关依法维护国家安全和侦查犯罪的活动提供技术支持和协助」[17][31]。

**《国家情报法》（NIL，2017 年施行，2018 年修正）**

- 第 7 条：「一切组织和公民」应当「依法支持、协助和配合国家情报工作」[18]。
- 第 14 条：国家情报工作机构可以「依照国家有关规定」要求有关组织和个人
  提供便利、协助 [18]。

**《个人信息保护法》（PIPL，2021-11-01 施行）**

- 第 41 条：中国主管机关处理外国司法或执法机关关于个人信息的请求，依照
  中国法律和有关条约、协定，或按照平等互惠原则处理；非经中国主管机关批准，
  个人信息处理者**不得**向外国司法或执法机关提供「存储于中华人民共和国
  境内的个人信息」[19]。

### 4.2 GDPR 第 48 条

GDPR 第 48 条（第三国法院判决或行政决定要求提供数据）规定：第三国法院
判决或行政决定要求控制者/处理者转移或披露个人数据时，**只有在**该请求
所依据的国际协定（例如请求国与欧盟或成员国之间的司法协助条约）生效的
情况下，才可被承认或执行；这不影响本章其他传输依据 [20]。

把 §4.1 与 §4.2 放在一起，会得到一个双向冲突结构：

- 中国主管机关依据 DSL 第 35 条、CSL 第 30 条、NIL 第 7/14 条要求中国
  主体提供数据；
- 依 GDPR 第 48 条，该要求不是「基于国际协定的请求」，不能仅因该决定
  而在 EU 内被承认或执行；
- 如果 EU 实体同时受中国母公司控制，且实际能够访问 EU 数据，就会面临
  「中国法要求提供」与「GDPR/SCC 要求抗辩或通知」的冲突 [12][20]。

### 4.3 中国是否存在类似 GDPR 第 48 条的反制条款

存在，至少两条：

- **DSL 第 36 条**：未经中国主管机关批准，不得向外国司法或执法机关提供
  存储于中国境内的数据 [16]；
- **PIPL 第 41 条**：未经中国主管机关批准，不得向外国司法或执法机关提供
  存储于中国境内的个人信息 [19]。

这两条是「阻断式」条款，方向与 GDPR 第 48 条相反：GDPR 第 48 条限制
第三国决定在 EU 的效力；DSL/PIPL 限制中国境内数据向外国执法机关的流出。
对 ClientFlow 的直接影响是：如果数据被复制到中国大陆，或中国员工可以
从中国大陆访问 EU 数据，那么当 EU 监管机构或客户要求提供数据时，供应商
可能以 DSL 第 36 条/PIPL 第 41 条为由拒绝或延迟 [16][19]。

### 4.4 欧盟对中国大陆的充分性认定状态

截至 2026-12-08，欧盟委员会充分性认定名单包括安道尔、阿根廷、巴西、加拿大
（商业组织）、法罗群岛、根西、以色列、马恩岛、日本、泽西、新西兰、韩国、
瑞士、英国、美国（参加 EU-US DPF 的商业组织）、乌拉圭和欧洲专利组织 [21]。
**中国大陆不在名单中**，该页面也没有列出任何正在进行的中国充分性程序 [21]。

英国在 2025-12-19 获得续期的充分性决定 [22]，但英国**不属于 EU**。
因此阿里云伦敦 `eu-west-1` 即使有英国充分性认定，也不满足 OD-06 的
「个人数据实际落盘在欧盟」要求 [1][21][22]。

### 4.5 中国法对境外子公司的域外效力

这是本节证据最弱的一环，必须单独标注：

- DSL 第 2 条与 CSL 第 2 条都以「境内」为适用起点 [16][17]；
- NIL 第 7 条使用「一切组织和公民」，没有明确的地域限定 [18]；
- 中国主管机关是否可以依 NIL/DSL/CSL 直接命令一家在荷兰注册、在德国运营
  数据中心的子公司交出 EU 数据，公开文献与监管实践存在不同解释；
- 本次调研**没有找到**欧盟法院、欧盟数据保护委员会或任一成员国监管机构
  就「中国云 EU 子公司的中国法义务」作出的确定性认定；也**没有找到**中国
  主管机关实际向这类 EU 子公司调取数据的公开案例。

因此，§4.1 的法条文本是确定的；「这些条款能否实际触达 EU 子公司」是
**有争议且证据不足**的。本文不把争议一方写成结论。

### 4.6 合同中的政府访问条款

- 腾讯云 DPA 纳入了 2021 版 EU SCC 第 1–18 条，其中第 14–15 条涉及
  当地法律评估与公共机关访问；DPA 还要求对政府请求作出及时通知 [12]。
- 阿里云 DPA 纳入 EU SCC，Module 2/3 分别适用于客户为控制者/处理者的
  情形，SCC 适用荷兰法 [14]。阿里云 DPA 对政府请求通知的具体措辞本次
  未在公开页面核实（见 §9）。
- 两家都没有在公开 DPA 中承诺「拒绝一切中国主管机关的数据请求」；
  SCC 第 15 条要求的是评估、抗辩、通知和最小化，而不是绝对拒绝 [12][14][32]。

## 5. 合同工具可用性

| 项目 | 阿里云 | 腾讯云 |
|---|---|---|
| 可签署的 GDPR DPA | 有：Data Processing Addendum / GDPR Addendum [14] | 有：International Data Processing Agreement [12] |
| EU SCC 版本与模块 | 2021 版 EU SCC；Module 2（客户为控制者）、Module 3（客户为处理者）[14] | 2021 版 EU SCC；Module 1、Module 2、Module 4；英国 IDTA [12] |
| SCC 适用法 | 荷兰法 [14] | 英格兰与威尔士法 [9][12] |
| 子处理者清单 | DPA 承诺维护清单，变更前至少 10 个工作日通知；客户可基于数据保护理由反对，无法解决时可终止受影响服务 [14] | 公开子处理者页面；新增/替换前通知，14 天反对期，沉默视为接受 [12][13] |
| EU-US DPF 框架 | Alibaba Cloud US LLC 与 Alibaba Cloud LLC 已认证 EU-US DPF、UK Extension、Swiss-US DPF [6] | 未在公开材料中找到 Tencent 实体参加 DPF 的记录 [34] |
| 数据落盘承诺 | Trust Center：仅在客户选择的 Region 存储和处理，未经同意不移动 [15]；但隐私政策明确提示传输可能前往「美国、新加坡和中国」[6] | DPA 无明确的区域落盘条款；隐私政策允许向有数据库或关联公司的国家传输，包括中国、新加坡、美国 [12][34] |
| 政府请求通知 | 未在公开 DPA 页面核实（§9） | DPA 要求及时通知 [12] |

需要特别注意阿里云的两段公开表述并不完全一致：Trust Center 说客户内容
留在所选 Region [15]；隐私政策则把中国列为可能的传输目的地之一 [6]。
两者可以同时成立（客户内容 vs. 账户/支持数据），但合同谈判时必须把
「哪些数据、由谁、从哪个国家访问」写清楚。

## 6. 技术可行性

### 6.1 阿里云法兰克福

- **完整 VM**：ECS 是 IaaS 虚拟机，交付操作系统级管理权限，可选 3 个
  可用区，支持自行安装 Docker Compose [1][29]。
- **满足五容器的最低规格**：`ecs.c7.xlarge`（4 vCPU / 8 GiB）在法兰克福
  可订购；第三方聚合页显示月订阅约 **US$103**，含 40 GB 系统盘 [25]。
  2 vCPU / 8 GiB 的 `ecs.g7.large` 约 US$72.78，但 vCPU 余量更小 [25]。
- **对象存储**：OSS 标准存储（LRS）法兰克福公开价为
  **US$0.0170/GB-月**（5 GB 以内免费）[23]。100 GB 约 US$1.70/月。
  OSS 提供 S3 兼容 API [36]。
- **负载均衡与 TLS**：经典/应用/网络负载均衡在法兰克福可用 [27]。
  ADR-111 的单 VM 拓扑由主机终结 TLS，因此负载均衡是可选组件，不是
  运行五容器的前置条件。

### 6.2 腾讯云法兰克福

- **完整 VM**：CVM 是 IaaS 虚拟机，交付操作系统级管理权限，法兰克福
  3 个可用区，可自行安装 Docker Compose [3][30]。
- **满足五容器的最低规格**：`S5.LARGE8`（4 vCPU / 8 GiB）在法兰克福
  可订购；第三方聚合页显示月订阅约 **US$55**，含 40 GB 系统盘 [26]。
- **对象存储**：COS 标准存储在海外区域公开价为
  **US$0.017/GB-月** [24]。100 GB 约 US$1.70/月。
  COS 提供 S3 兼容 API [37]。
- **负载均衡与 TLS**：CLB 在法兰克福可用 [28]。同样，单 VM 拓扑不需要
  额外负载均衡。

### 6.3 共同限制

- 两家价格都不含公网带宽。阿里云按流量或固定带宽计费，腾讯云按带宽/
  流量计费；本次未把带宽纳入月费 [23][24]。
- 两家都没有在本次调研中确认「对象存储与 VM 在同一可用区」的成本差异；
  同区域端点已确认 [2][4]。
- 两家的国际站与中国站是不同产品/合同体系；本评估只使用国际站公开文档
  [5][9][33]。

## 7. 与现有四个候选的并排对比

| 候选 | 区域 | 4 vCPU / 8 GB 服务器月费 | 100 GB 对象存储（同区域） | 运维形态 | 法域与落盘事实 | 控制链 |
|---|---|---|---|---|---|---|
| Hetzner | Helsinki `HEL1` | 约 €44（CPX32，4/8/160）[35] | 另计（未单列）[35] | 单 VM 自管 Docker Compose [35] | 区域即机房；DPA 约定处理活动仅在 EU/EEA [35] | 德国公司，未发现美国母公司控制链 [35] |
| Hetzner | Nuremberg `NBG1` | 同上 [35] | 另计（未单列）[35] | 同上 [35] | 德国机房 [35] | 同上 [35] |
| Scaleway | Paris `fr-par` | 约 €42（DEV1-L，含 1 TB 对象存储）[35] | 已含 1 TB [35] | 单 VM 自管 Docker [35] | 法国区域；DPA 默认 EU 落盘 [35] | 法国公司 [35] |
| OVHcloud | Gravelines `GRA` | 约 €60（b3-8，含 1 TB 对象存储）[35] | 已含 1 TB [35] | 单 VM 自管 Docker [35] | 法国机房；Public Cloud VM [35] | 法国公司 [35] |
| 阿里云 | Frankfurt `eu-central-1` | 约 US$103 / €95（`ecs.c7.xlarge`）[25] | 约 US$1.70 / €1.6 [23] | 单 VM 自管 Docker Compose [1][29] | 德国机房；Trust Center 称留在所选 Region [15]；隐私政策把中国列为可能传输地 [6] | EEA 签约主体为荷兰公司 [5]；最终控制方为开曼注册、主要经营在杭州的 Alibaba Group [8] |
| 腾讯云 | Frankfurt `eu-frankfurt` | 约 US$55 / €51（`S5.LARGE8`）[26] | 约 US$1.70 / €1.6 [24] | 单 VM 自管 Docker Compose [3][30] | 德国机房；DPA 无明确区域落盘条款 [12]；隐私政策允许向中国/新加坡/美国传输 [34] | EEA 签约主体为荷兰公司 [9]；最终母公司为开曼注册、主要经营在深圳的 Tencent Holdings [10][11] |

口径说明：Scaleway 与 OVHcloud 的数字按现有备忘录口径包含 1 TB 对象存储；
Hetzner 与本次两家只计服务器，对象存储另列。公网流量、VAT、快照和运维
时间均未计入 [35]。阿里云与腾讯云的服务器价格来自第三方聚合页，不是
控制台报价 [25][26]。

四个维度的读法：

- **成本**：腾讯云法兰克福的指示性服务器月费低于阿里云法兰克福，与
  Hetzner CPX32 同一量级；阿里云法兰克福约为 Hetzner 的两倍 [25][26][35]。
- **规格**：两家都能提供 4 vCPU / 8 GB 和 40 GB 以上系统盘，满足五容器
  试点；阿里云的同规格单价更高，腾讯云与欧洲候选接近 [25][26][35]。
- **运维负担**：五家都是单 VM 自管 Docker Compose；中国云多一层国际站
  账号/KYC、控制台语言与跨境支持流程，具体耗时本次未量化 [5][9]。
- **法域风险**：Hetzner/Scaleway/OVHcloud 是 EU 公司、区域在 EU、没有
  第三国母公司控制链 [35]；阿里云/腾讯云的合同相对方在 EU，但最终控制方
  在中国大陆，中国未获得欧盟充分性认定，且两家公开政策都保留向中国传输
  或由中国团队访问的可能性 [6][8][10][11][12][21][34]。

## 8. 需要满足什么条件才可用

以下只列条件，不评价可行性，也不表示任何条件组合足以满足 OD-06。

1. **数据分类**：明确哪些数据可以进入该云。若只存非个人数据、静态资源、
   构建产物或灾备密文，个人数据落盘问题不触发；若存客户个人数据，进入
   第 2 条及以下。
2. **传输影响评估（TIA）**：按 Schrems II 与 SCC 第 14–15 条，对「EU →
   中国」的潜在访问路径做书面评估，记录中国法条款、实际访问路径、补充
   措施及残余风险 [12][20][32]。
3. **合同相对方**：与 EEA 实体（Alibaba (Netherlands) B.V. 或
   Tencent Cloud Europe B.V.）签约，而不是与中国或新加坡实体签约 [5][9]。
4. **SCC 与 DPA**：签署包含 2021 版 EU SCC 的 DPA，确认模块与客户角色
   匹配（控制者→处理者用 Module 2；处理者→处理者用 Module 3）[12][14]。
5. **子处理者审查**：取得完整子处理者清单，逐项确认是否存在中国大陆的
   处理或远程访问；对新增子处理者保留反对权 [12][13][14]。
6. **访问路径限制**：合同写入「EU 数据仅由 EU 境内人员访问」「禁止从中
   国大陆远程登录生产环境」「支持工单不得附带个人数据」等条款，并在技术
   上验证（审计日志、堡垒机、IP 白名单）。
7. **密钥控制**：个人数据在写入云前由客户在 EU 持有密钥加密（BYOK/HYOK），
   云厂商无法单独解密；密钥托管与轮换留在 EU。
8. **数据本地化条款**：合同写入 Region-only 存储、不得未经同意迁移、
   删除证明与退出迁移协助 [15]。
9. **客户告知**：在隐私政策、DPA 与客户合同中披露第三国访问风险与该云
   的法域位置；如客户要求，提供 TIA 摘要。
10. **法律意见**：由 EU 律师就「中国法对 EU 子公司的实际触达」出具书面
    意见，并明确该意见不构成对监管机构立场的保证。
11. **持续监控**：监控 CSL 2025 年修正的实施、DSL/PIPL 配套规则、欧盟
    充分性名单变化，以及中国云厂商 DPA/子处理者清单变更 [17][21][31]。
12. **退出计划**：预先定义迁移到 EU 供应商的步骤、数据导出格式、删除
    时限与验证方式。

## 9. 无法核实或证据不足的项

以下各项**没有**用推测填补：

1. **Alibaba (Netherlands) B.V. 的直接股权链**：LEI 记录以
   “NATURAL_PERSONS” 为由不披露母公司 [6]；只能从英国实体 PSC 和集团
   20-F 推断最终控制方 [7][8]。
2. **阿里云法兰克福数据中心的运营实体**：本次未找到阿里云官方页面明确
   列出德国数据中心运营公司；腾讯云对应实体为 Kite Bird Germany GmbH [13]。
3. **阿里云公开子处理者清单的 URL**：DPA 承诺维护清单并提前通知，但本次
   未定位到公开可访问的清单页面 [14]。
4. **阿里云 DPA 的政府请求通知措辞**：公开页面未给出与腾讯云同等明确的
   通知条款 [14]。
5. **腾讯云法兰克福的区域落盘承诺**：DPA 没有明确写「数据只存储在所选
   Region」；本次未找到同等条款 [12]。
6. **腾讯云是否参加 EU-US DPF**：未在公开合规材料中找到记录；即使参加，
   DPF 也不是 EU→中国的传输工具，不改变本评估 [34]。
7. **中国主管机关是否实际向中国云的 EU 子公司调取过数据**：未找到公开
   案例；无法据此证明「从未发生」或「经常发生」。
8. **NIL/DSL/CSL 对 EU 子公司的域外效力**：公开解释不一致，且没有 EU
   监管机构或法院的确定性认定（§4.5）[16][17][18]。
9. **公网带宽、VAT、快照、跨区备份成本**：本次未建模 [23][24]。
10. **阿里云/腾讯云国际站账号的 KYC 时长与所需材料**：未注册账号，未核实。
11. **服务器价格**：来自第三方聚合页，不是控制台报价；实际价格可能随
    计费方式、承诺期、促销变化 [25][26]。
12. **腾讯云的欧洲注册地址**：ToS 写 Strawinskylaan 3127，LEI 记录写
    Buitenveldertselaan 5；以最新注册记录为准 [9][10]。
13. **腾讯云 ToS 的英国覆盖**：本次抓取的表只写「EEA 与瑞士」，未单列
    英国；不同版本文档存在差异，签约前需确认 [9]。

## 10. 所有者需要回答的问题

以下选项互斥，供之后用决策弹框呈现。本文不替所有者选择。

1. **维持 OD-06，不重开**：只在现有 EU 供应商（Hetzner / Scaleway /
   OVHcloud 等）中做 OD-07；中国云不进入候选。
2. **重开 OD-06，允许中国云 EU 节点进入候选**：前提是满足 §8 的全部条件；
   OD-07 的比较范围扩大到阿里云法兰克福与腾讯云法兰克福。
3. **重开 OD-06，但只允许中国云承载非个人数据**：个人数据仍留在 EU 供应商；
   中国云只用于静态资源、构建产物、灾备密文或非个人数据。
4. **暂不决定**：先取得 EU 律师对中国法域风险的书面意见，再决定是否
   重开 OD-06。

## 11. 来源

1. Alibaba Cloud — ECS: Public cloud regions and zones（法兰克福
   `eu-central-1`、伦敦 `eu-west-1`、巴黎 `eu-west-2`、阿姆斯特丹
   `eu-west-3` 及可用区）。
   <https://www.alibabacloud.com/help/en/ecs/user-guide/regions-and-zones>
2. Alibaba Cloud — OSS endpoint URLs: public, internal, and dual-stack
   （`oss-eu-central-1`、`oss-eu-west-1`、`oss-eu-west-2`）。
   <https://www.alibabacloud.com/help/en/oss/user-guide/regions-and-endpoints>
3. Tencent Cloud — Regions and Zones（`eu-frankfurt`，3 个可用区）。
   <https://www.tencentcloud.com/document/product/213/6091>
4. Tencent Cloud — Cloud Object Storage: Regions and Access Endpoints
   （`cos.eu-frankfurt.myqcloud.com`）。
   <https://staticintl.cloudcachetci.com/doc/pdf/product/pdf/436_6229_en.pdf>
5. Alibaba Cloud — International Website Membership Agreement（EEA →
   Alibaba (Netherlands) B.V.；UK/瑞士/非 EEA 欧洲 → Alibaba Cloud
   (Europe) Limited, company no. 06721521）。
   <https://www.alibabacloud.com/help/en/legal/latest/alibaba-cloud-international-website-membership-agreement>
6. Alibaba Cloud — International Website Privacy Policy（EEA 控制者；
   DPF 认证实体；传输目的地包括美国、新加坡和中国）。
   <https://www.alibabacloud.com/help/en/legal/latest/alibaba-cloud-international-website-privacy-policy>
7. UK Companies House — Alibaba Cloud (Europe) Limited, company 06721521,
   persons with significant control（Alibaba Group Holding Limited，
   75% 以上持股与表决权）。
   <https://find-and-update.company-information.service.gov.uk/company/06721521/persons-with-significant-control>
8. Alibaba Group Holding Limited — 2026 SEC Form 20-F（开曼群岛注册；
   主要经营地址杭州）。
   <https://data.alibabagroup.com/ecms-files/1514386754/8b1bf7fc-dc6b-4630-8759-45945e93dfac/2026%20SEC%20Form%2020-F.pdf>
9. Tencent Cloud — Terms of Service（EEA 与瑞士 → Tencent Cloud Europe
   B.V.；适用法英格兰与威尔士）。
   <https://www.tencentcloud.com/document/product/1016/30270>
10. LEI.report — Tencent Cloud Europe B.V.（LEI
    254900G2KBW2GMLYAS29；最终母公司 Tencent Holdings Limited）。
    <https://lei.report/LEI/254900G2KBW2GMLYAS29/>
11. Tencent Holdings Limited — Annual Report 2025（开曼群岛注册；主要
    业务通过深圳实体开展）。
    <https://static.www.tencent.com/uploads/2026/04/09/62d786fcf3d3c8cb7e54791ee95439ac.pdf>
12. Tencent Cloud — International Data Processing Agreement（SCC
    Module 1/2/4、英国 IDTA、子处理者、政府请求通知）。
    <https://www.tencentcloud.com/document/product/1085/78310>
13. Tencent Cloud — Sub-processors and Other Third Parties（法兰克福
    基础设施实体 Kite Bird Germany GmbH）。
    <https://www-sg.tencentcloud.com/document/product/1033/32281>
14. Alibaba Cloud — Data Processing Addendum（Module 2/3、荷兰法、
    子处理者清单与 10 个工作日通知）。
    <https://www.alibabacloud.com/help/en/legal/latest/fe2cxg>
15. Alibaba Cloud — Trust Center FAQ（仅在客户选择的 Region 存储和处理，
    未经同意不移动）。
    <https://www.alibabacloud.com/trust-center/faq>
16. DigiChina — Translation: Data Security Law of the People's Republic of
    China（第 2、35、36 条）。
    <https://digichina.stanford.edu/work/translation-data-security-law-of-the-peoples-republic-of-china/>
17. Data Compliance & AI Law — Cybersecurity Law of the People's Republic
    of China (2025 Amendment)（第 2、30 条）。
    <https://ai.intlaws.com/en/compliance/china/csl/>
18. China Law Translate — PRC National Intelligence Law（第 7、14 条）。
    <https://www.chinalawtranslate.com/en/national-intelligence-law-of-the-p-r-C-2017/>
19. DigiChina — Translation: Personal Information Protection Law of the
    People's Republic of China（第 41 条）。
    <https://digichina.stanford.edu/work/translation-personal-information-protection-law-of-the-peoples-republic-of-china-effective-nov-1-2021/>
20. GDPR — Article 48（第三国法院判决/行政决定的承认与执行）。
    <https://gdpr-info.eu/art-48-gdpr/>
21. European Commission — Data protection adequacy for non-EU countries
    （充分性名单；中国不在其中）。
    <https://commission.europa.eu/law/law-topic/data-protection/international-dimension-data-protection/adequacy-decisions_en>
22. UK ICO — Receiving personal information from the EEA（英国充分性
    决定的续期）。
    <https://ico.org.uk/for-organisations/uk-gdpr-guidance-and-resources/international-transfers/receiving-personal-information-from-the-eea/>
23. Alibaba Cloud — OSS Pricing（法兰克福 Standard LRS
    US$0.0170/GB-月，5 GB 以内免费）。
    <https://www.alibabacloud.com/en/product/oss/pricing>
24. Tencent Cloud — COS Billing（海外区域标准存储 US$0.017/GB-月）。
    <https://www.tencentcloud.com/document/product/436/10373>
25. MofCloud — Alibaba Cloud Intl `ecs.c7.xlarge`（4 vCPU / 8 GiB，
    法兰克福，月订阅约 US$103，含 40 GB 系统盘）。
    <https://mofcloud.com/tools/servers/AlibabaCloudIntl/ecs.c7.xlarge>
26. MofCloud — Tencent Cloud Intl `S5.LARGE8`（4 vCPU / 8 GiB，
    法兰克福，月订阅约 US$55，含 40 GB 系统盘）。
    <https://mofcloud.com/tools/servers/TencentCloudIntl/S5.LARGE8>
27. Alibaba Cloud — CLB regions and zones（法兰克福、伦敦、巴黎；巴黎
    仅四层）。
    <https://www.alibabacloud.com/help/en/slb/classic-load-balancer/product-overview/regions-that-support-clb>
28. Tencent Cloud — Cloud Load Balancer 文档（法兰克福支持 CLB）。
    <https://main.qcloudimg.com/raw/document/intl/product/pdf/tencent-cloud_214_8846_en.pdf>
29. Alibaba Cloud — ECS compute-optimized instance families（c7 系列）。
    <https://www.alibabacloud.com/help/en/ecs/user-guide/compute-optimized-instance-families>
30. Tencent Cloud — Cloud Virtual Machine 产品文档（IaaS 虚拟机，可自定义
    CPU、内存、磁盘、网络）。
    <https://www.tencentcloud.com/document/product/213/495>
31. NPC Observer / 全国人大 — 2025 年《网络安全法》修正（2026-01-01
    施行）。
    <https://en.npc.gov.cn.cdurl.cn/2025-10/29/c_1136120.htm>
32. European Commission — Standard Contractual Clauses (SCC)（2021 版）。
    <https://commission.europa.eu/law/law-topic/data-protection/international-dimension-data-protection/standard-contractual-clauses-scc_en>
33. Alibaba Cloud — 国际站账号与中国站账号的区别（国际站合同体系）。
    <https://www.alibabacloud.com/help/en/account/aliyun-vs-alibaba-cloud>
34. Tencent — Privacy Policy / Terms & Policies（跨境传输目的地包括中国、
    新加坡、美国；未找到 DPF 记录）。
    <https://main.qcloudimg.com/raw/document/intl/product/pdf/tencent-cloud_301_8628_en.pdf>
35. 本仓库 — [OD-07 hosting candidates memo](od-07-hosting-candidates.md)
    （Hetzner / Scaleway / OVHcloud 的区域、价格、DPA 与法域事实）。
36. Alibaba Cloud — S3 and S3 Vectors APIs on OSS: supported operations
    and limitations。
    <https://www.alibabacloud.com/help/en/oss/developer-reference/compatibility-with-amazon-s3>
37. Tencent Cloud — Accessing COS with AWS S3 SDK（COS 提供 S3 兼容 API）。
    <https://www.tencentcloud.com/document/product/436/32537>
