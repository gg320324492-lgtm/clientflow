# Hosting candidates memo (CF-100)

- **Status:** Research complete; **no decision made**
- **Decision it serves:** OD-07 — hosting provider and region
- **Date:** 2026-12-08
- **Scope:** desktop research only. No provider account was created, no
  credential was used, no deployment was performed and no charge was incurred.
- **Related:** [OD-07](../decisions/OPEN_DECISIONS.md),
  [ADR-111](../adr/ADR-111-deployment-topology.md),
  [deployment artifacts](deployment-artifacts.md),
  [email provider selection memo](cf-062-email-provider-selection.md)
- **Hard constraints already approved by the Owner:** OD-06 (personal data must
  be stored in the EU), OD-03 (SparkPost EU for the first email path),
  single-operator operations, cost sensitivity, no multi-region and no
  Kubernetes for the pilot, no Redis (OD-14).

> **本文不构成决定。** OD-07 仍由所有者裁决；本文只整理可核查的证据、
> 成本和风险，供决策弹框使用。本文不推荐任何候选，也不把任何候选标为
> 已选或已批准。

> **价格口径。** 除特别说明外，价格为 2026-12-08 抓取到的公开标价，
> 不含 VAT，按每月 730 小时估算，且不含域名、流量超额、快照增长和
> 人工运维时间。托管商在 2026 年内调整过价格，下单前必须以控制台报价为准。

## 1. 决策背景

试点拓扑已在 [ADR-111](../adr/ADR-111-deployment-topology.md) 定稿：单台
VM 上跑 Docker Compose，服务为 `web`、`api`、`worker`、`scheduler`、
`postgres`，只有 `web` 对外发布，TLS 由主机终结。部署产物刻意与主机无关，
见 [deployment artifacts](deployment-artifacts.md)。

因此 OD-07 实际要回答的是四个相互关联的问题：

1. 选哪家 IaaS / PaaS；
2. 选哪个 EU 区域（决定数据落盘国家）；
3. 最低可用规格与月度成本；
4. 备份、TLS、监控由谁承担。

本文把这四点拆成一张总览表和四张维度表；每个单元格都标注证据编号，
编号对应 §9 的来源列表。

## 2. 候选总览

| 候选 | EU 区域（城市 / 代码） | 公司注册地 | 是否允许单 VM 自管 Docker Compose | 满足 5 容器的最低规格 | 指示性月费（不含 VAT） |
|---|---|---|---|---|---|
| **Hetzner** | Falkenstein `FSN1`、Nuremberg `NBG1`、Helsinki `HEL1` [1] | 德国 [7][8] | 是；完整 root VM，Docker CE 可一键安装 [1] | 4 vCPU / 8 GB / 80 GB NVMe（CX33）或 4/8/160（CPX32）[2][3] | 约 €44（CPX32，当前可订购）；若 CX33 可订购则约 €18 [2][3][4][5][6] |
| **Scaleway** | Paris `fr-par`、Amsterdam `nl-ams`、Warsaw `pl-waw` [12] | 法国 [13][14] | 是；完整 VM，自行安装 Docker [11] | 4 vCPU / 8 GB（DEV1-L 或 BASIC3-X2C-8G）[11] | 约 €42（DEV1-L + IPv4 + 1 TB 单可用区对象存储）[11][15][18] |
| **OVHcloud** | Gravelines `GRA`、Roubaix `RBX`、Strasbourg `SBG`、Frankfurt `LIM`、Warsaw `WAW` [19] | 法国 [23][24] | 是；Public Cloud 完整 VM，自行安装 Docker [19][21] | 2 vCPU / 8 GB（b3-8）[20] | 约 €60（b3-8 + IPv4 + 50 GB 本地盘 + 1 TB 对象存储）[20][21] |
| **Fly.io**（对照） | Amsterdam `ams`、Stockholm `arn`、Paris `cdg`、Frankfurt `fra` [27] | 美国 [29][30] | **否**；Machines 运行容器，不是单 VM + Compose [31] | 无「VM」概念；按 Machine 组合 | 约 US$35–45（2x shared CPU / 4 GB + 50 GB volume + IPv4）[28] |
| **Render**（对照） | Frankfurt（EU Central）[34][39] | 美国 [37][38] | **否**；每个服务独立 Docker 部署，不支持 Compose [35] | 无「VM」概念；按服务计费 | 约 US$40–47（3 个服务 + 1 GB Postgres）[36] |

> 「满足 5 容器的最低规格」是工程估算，不是供应商承诺。`postgres` 是主要
> 内存占用；2 vCPU / 4 GB 可以跑通试点，但备份、迁移和并发发送时余量很小。
> 4 vCPU / 8 GB 是更稳妥的起点。

## 3. 维度一：EU 落盘与法域

| 候选 | 明确的 EU 落盘 | DPA / SCC | 非 EU 政府调取风险（CLOUD Act 等） | 需要所有者确认的点 |
|---|---|---|---|---|
| **Hetzner** | 区域即机房：`FSN1`/`NBG1` 在德国，`HEL1` 在芬兰；DPA 约定处理活动仅在 EU/EEA 进行 [1][8] | 标准 DPA，客户在账户内签署；§3 规定第三国传输须事先同意并具备 GDPR 第 44 条以下保障 [7][8] | 德国公司，非美国公司；未发现美国母公司的控制链。若只使用 EU 区域，数据落在 EU [7][8] | 签约主体、DPA 是否覆盖所选区域、备份对象存储是否同区域 |
| **Scaleway** | 默认 EU；Paris / Amsterdam / Warsaw 均为 EU；DPA 第 11 条要求客户选择区域，且未经告知不得将个人数据传出 EU [12][14] | 标准 DPA 与合同公开可下载；含 GDPR 处理者条款 [13][14] | 法国公司，非美国公司；DPA 以 EU 为默认落盘地 [13][14] | 若选 Amsterdam，确认荷兰区域与法国总部支持链；DPA 子处理者清单 |
| **OVHcloud** | Gravelines / Roubaix / Strasbourg 在法国，Frankfurt 在德国，Warsaw 在波兰 [19] | 有标准 DPA；但公开页面同时存在 **OVH US LLC** 与 **OVH 爱尔兰实体** 两个版本 [23][24] | 法国集团，但集团有美国实体；CLOUD Act 是否可触及取决于**签约主体**与数据控制链 [23][24] | 必须确认签约方是 EU 实体而非 `OVH US LLC`；确认 DPA 版本与所选区域 |
| **Fly.io** | 区域固定 Machine 与 Volume 的物理位置；EU 区域可用 [27] | 每个套餐均可签 DPA；采用 2021 EU SCC Module 2，并声明 EU-US DPF 认证 [29][30] | **美国公司**，受 CLOUD Act 管辖；官方未给出 blanket「EU data residency」保证 [29][30][33] | 平台日志/指标的实际存储位置；TLS 在 global edge 终结带来的传输路径 |
| **Render** | Frankfurt 是唯一 EU 区域；区域创建后不可迁移 [34][39] | 公开 DPA，含 SCC / DPF 机制 [37][38] | **美国公司**，受 CLOUD Act 管辖；隐私政策明确可能向美国传输并依赖 SCC/DPF [38] | 是否接受「EU 区域 + 美国母公司」的组合；正式 residency 承诺缺失 |

**判断口径。** OD-06 要求的是「个人数据实际落盘在 EU」，不是「区域设置
指向 EU」。Hetzner、Scaleway、OVHcloud 的 IaaS 区域满足这一点，前提是
对象存储、快照和备份也选在同一 EU 区域。Fly.io 与 Render 的 EU 区域能把
主要计算和数据库放在 EU，但两家都是美国公司，且没有公开的、无条件的
EU data residency 承诺；Fly.io 的平台日志位置还有社区侧证据指向美国 [33]。
因此这两家只能作为「托管 PaaS 对照」，不能直接视为满足 OD-06 的等价选项。

## 4. 维度二：Docker 支持与拓扑匹配

| 候选 | 单 VM + Docker Compose | 是否强制托管容器服务 | 对现有产物的影响 |
|---|---|---|---|
| **Hetzner** | 支持。完整 root VM，Docker CE 在 one-click apps 中 [1] | 否；Kubernetes 是可选项，不是前提 | `docker-compose.staging.yml` 可原样使用；只需补主机级反向代理 |
| **Scaleway** | 支持。Instances 是完整 Linux VM，可自行安装 Docker [11] | 否；Kubernetes 是可选项 | 同上 |
| **OVHcloud** | 支持。Public Cloud 实例是完整 VM [19][21] | 否；Kubernetes 是可选项 | 同上 |
| **Fly.io** | **不支持原义上的 Compose**。`flyctl` 可把 Compose 文件展开为多容器 Machine，但服务发现、卷、重启和备份语义都不同 [31] | 是；必须使用 Machines / Managed Postgres 等平台原语 | 需要重写部署单元；`postgres` 与备份脚本不能按现拓扑直接复用 |
| **Render** | **不支持 Compose**。每个服务从 Dockerfile 或镜像独立部署 [35] | 是；必须使用 Render 的 Web Service / Worker / Cron Job / Postgres | 需要把 5 个容器拆成多个 Render 资源；本机备份脚本不再适用 |

ADR-111 选的是「单 VM + Compose」，原因是单操作者、可复现、与本地一致。
三家 IaaS 都能原样承载这个拓扑；两家 PaaS 都会把「一个 Compose 栈」
拆成「多个平台资源」，从而改变故障域、备份方式和运维模型。

## 5. 维度三：规格、成本与网络

| 候选 | 代表规格（vCPU / RAM / 磁盘） | 月费（不含 VAT） | 公网 IPv4 | 出站流量 | 备注 |
|---|---|---|---|---|---|
| **Hetzner CX33** | 4 / 8 GB / 80 GB NVMe [2] | €8.99（HEL1）[2] | €0.50/月 [4] | EU 区域含 20 TB [2] | CX 全线（含 CAX ARM）抓取时均标为 `not available`；下单前需确认库存 [2] |
| **Hetzner CPX32** | 4 / 8 GB / 160 GB NVMe [3] | €30.49（HEL1）/ €35.99（NBG1）[3] | €0.50/月 [4] | EU 区域含 20 TB [3] | `FSN1` 未在 CPX22/CPX32 的可选区域中列出 [3] |
| **Hetzner CX23** | 2 / 4 GB / 40 GB NVMe [2] | €5.99（HEL1）[2] | €0.50/月 [4] | EU 区域含 20 TB [2] | 理论最低成本方案，但当前同样标为 `not available` [2] |
| **Scaleway DEV1-L** | 4 / 8 GB（本地 SSD）[11] | €31.27 [11] | 单独计费，IPv6 更便宜/免费 [18] | 实例价格按带宽上限包含出站，不另收 egress [11] | 共享 vCPU；适合试点 |
| **Scaleway BASIC3-X2C-8G** | 2 / 8 GB [11] | €43.23 [11] | 单独计费 [18] | 同上 [11] | 新一代通用型，价格高于 DEV1 |
| **OVHcloud b3-8** | 2 / 8 GB [20] | €45.00（2026-10-01 起）[20] | €1.97/月（2026-10-01 起）[20] | 以价格表为准 [21] | 本地盘另计，约 €0.11/GB/月 [20] |
| **Fly.io** | shared-cpu-2x，2 GB 起 [28] | US$13.39 起；加 2 GB 约 +US$12 [28] | 专用 IPv4 US$2/月 [28] | US$0.02/GB（欧洲）[28] | 不是单 VM；按 Machine + Volume 计费 [28] |
| **Render** | 每服务最低「less than 1 CPU / 512 MB」[36] | 每个服务 US$7/月起；1 GB Postgres US$19/月 [36] | 无单独 VM/IP 概念 | Pro 含 25 GB，超额 US$0.15/GB [36] | 3 个常驻服务 + Postgres 约 US$40–47 [36] |

**Hetzner 成本样例（HEL1，含备份与异地对象存储）：**

| 项目 | 月费 |
|---|---:|
| CX33（4/8/80） | €8.99 |
| Primary IPv4 | €0.50 |
| Backup（服务器价格 20%，含 7 个槽位） | €1.80 |
| Object Storage 1 TB（含 1 TB 出站） | €6.49 |
| **合计（不含 VAT）** | **约 €17.78** |

来源：[2][4][5][6]。**注意：抓取时 Hetzner 的 Cost-Optimized 页面上 CX23、
CX33、CX43、CX53 与 CAX11、CAX21、CAX31、CAX41 全部带 `not-available`
标记；上表 €17.78 只表示「若能订购 CX33」的成本，不是当前可下单价格。**
当前可订购的 CPX32（HEL1）版本约为 €43.58/月
（€30.49 + €0.50 + €6.10 + €6.49）[3][4][5][6]。

**Scaleway 成本样例（Paris，含对象存储）：** DEV1-L €31.27 + IPv4（按
控制台费率）+ 1 TB 单可用区 Standard 对象存储约 €8.03 ≈ **€42 左右**
[11][15][18]。若 4 GB 足够，DEV1-M（3/4）€14.74，总成本约 €26 左右 [11]。

**OVHcloud 成本样例（GRA，含对象存储）：** b3-8 €45.00 + IPv4 €1.97 +
50 GB 本地盘约 €5.50 + 1 TB 对象存储约 €8 ≈ **€60 左右** [20][21][22]。

**PaaS 成本样例：** Fly.io 单区域 4 GB Machine + 50 GB volume + IPv4 约
US$35–45 [28]；Render 3 个常驻服务 + 1 GB Postgres 约 US$40–47，另加
带宽超额 [36]。两者都还没有算多服务拆分后增加的实例数。

## 6. 维度四：存储、备份、TLS 与运维

| 候选 | 块存储 / 快照 | 异地备份目标（对象存储） | TLS / 反向代理 | 监控告警 | 单操作者负担 |
|---|---|---|---|---|---|
| **Hetzner** | Cloud Volumes 与 snapshots 按 GB/月计费；Backup 为服务器价格 20%，含 7 个槽位 [5] | S3 兼容 Object Storage，位于 `FSN1`/`NBG1`/`HEL1`，€6.49/月含 1 TB 存储 + 1 TB 出站 [6] | 无强制托管 LB；推荐在主机上跑 Caddy/Nginx + Let's Encrypt；可选 Cloud Load Balancer [10] | 控制台提供基础资源图表；完整指标/告警可部署 Prometheus + Grafana Cloud App [9] | 低：控制台简单，VM 内全部可控；备份脚本已在仓库中 [1][5][deployment artifacts](deployment-artifacts.md) |
| **Scaleway** | Block Storage 与 snapshots 按 GB/月计费 [15] | S3 兼容 Object Storage；单可用区约 €0.008/GB/月，多可用区约 €0.016/GB/月 [15] | Load Balancer 可直接签发 Let's Encrypt 证书并做 TLS 终结；也可在 VM 上跑 Caddy [16] | Cockpit 提供指标、日志、Grafana 和告警；有免费额度，超出按用量计费 [17] | 中低：监控比 Hetzner 更完整，控制台/文档稍复杂 [12][17] |
| **OVHcloud** | Block Storage 与 snapshots 按 GB/月计费；2026-10-01 起本地盘单独计费 [20][21] | S3 兼容 Object Storage，无出站/API 费用；约 US$0.008/GiB/月（3-AZ Standard，1-AZ 更低）[21][22] | Public Cloud Load Balancer 支持 Let's Encrypt 与 `TERMINATED_HTTPS` [25][26] | 基础指标可用；完整可观测性需启用额外产品，增加配置量 [21] | 中高：OpenStack 概念多，控制台和配额管理更重 [19][21] |
| **Fly.io** | Volumes US$0.15/GB/月；快照 US$0.08/GB/月，前 10 GB 免费 [28] | 依赖 Fly Volumes / 外部对象存储；无独立 EU 对象存储产品 [28] | Fly 托管 Let's Encrypt 证书，TLS 在 Fly edge 终结 [32] | 平台提供基础指标与日志；深度告警需外接 [29] | 低（平台托管），但拓扑被改写；日志落盘位置需额外确认 [31][33] |
| **Render** | 托管 Postgres 提供自动备份；无 S3 兼容对象存储产品 [36] | 需外接 S3 兼容存储；Frankfurt 是唯一 EU 区域 [39] | 自动 TLS / 托管证书 [40] | 内置指标、日志和通知；深度可观测性需外接 [36] | 低（平台托管），但服务拆分和成本随实例数增长 [35][36] |

## 7. 被排除的候选及理由

以下排除是**本文档的调研范围排除**，不是所有者决定。

| 候选 / 类别 | 排除理由 |
|---|---|
| **AWS / Azure / GCP 的 EU 区域** | 技术上可跑单 VM + Docker，但不符合「单操作者、成本敏感、试点」的取舍：IAM、网络、账单和合规面显著更重；三家均为美国公司，CLOUD Act 评估不可省略。本文不把它们放进短名单 [ADR-111](../adr/ADR-111-deployment-topology.md)。 |
| **DigitalOcean / Linode (Akamai) / Vultr** | 有 EU 区域，但均为美国公司；在 OD-06 已批准 EU-only 落盘的背景下，需要额外做法域与 CLOUD Act 论证，性价比不如三家 EU 供应商 [OD-06](../decisions/OPEN_DECISIONS.md)。 |
| **Hetzner 美国区域（Ashburn / Hillsboro）与新加坡** | 直接违反 OD-06 的 EU 落盘要求 [1]。 |
| **OVHcloud 英国区域（Erith）** | 英国不在 EU；不符合 OD-06 [19]。 |
| **Scaleway 的非 EU 区域** | 本文只评估 Paris / Amsterdam / Warsaw；其他区域不满足 OD-06 [12]。 |
| **Kubernetes 托管服务（任何供应商）** | ADR-111 已判定试点阶段 Kubernetes 运维过重；本文不评估 [ADR-111](../adr/ADR-111-deployment-topology.md)。 |
| **只提供托管容器、不能给 root VM 的 PaaS** | 无法原样运行「单 VM + Compose」；若选此类平台，必须重新设计部署单元和备份路径。Fly.io / Render 作为对照保留在 §2–§6，但在拓扑匹配维度上不满足假设 [31][35]。 |

## 8. 所有者需要回答的问题

> 以下选项互斥。无论选哪个，都不改变 OD-06 的 EU 落盘约束；区别在于
> 国家、供应商、成本和运维模型。

**Q1（主问题）：OD-07 选择哪个托管商与区域？**

| 选项 | 内容 | 主要后果 |
|---|---|---|
| **A. Hetzner Helsinki (`HEL1`)** | CX33（4/8/80）或 CPX32（4/8/160）；对象存储放 `HEL1` | 德国公司、芬兰落盘；成本取决于 CX 是否可订购：CX 全线当前标为不可订购，可订购的 CPX32 约 €43.58/月，与 Scaleway 基本持平 |
| **B. Hetzner Germany (`FSN1` / `NBG1`)** | CPX32（NBG1）或 CCX 专用核；对象存储放 `NBG1`/`FSN1` | 数据落在德国；`FSN1` 未列出 CPX22/CPX32，需确认可用规格；成本高于 HEL1 |
| **C. Scaleway Paris (`fr-par`)** | DEV1-L（4/8）或 BASIC3-X2C-8G；对象存储放 Paris | 法国落盘；Cockpit 监控更完整；与可订购的 Hetzner CPX32 基本持平；只有 CX33 可订购时才低于 Hetzner |
| **D. OVHcloud Gravelines (`GRA`)** | b3-8（2/8）+ 本地盘 + 对象存储 `GRA` | 法国落盘；OpenStack/LB 能力完整；IaaS 成本最高，运维概念最多 |
| **E. 托管 PaaS（Fly.io `fra`/`cdg`/`ams`，或 Render Frankfurt）** | 放弃单 VM + Compose，改用平台原语 | 运维最少，但需要重写部署与备份；两家均为美国公司，且无无条件的 EU residency 承诺；与 ADR-111 的拓扑假设冲突 |

**Q2（若选 A–D）：备份是否必须与主机不同供应商？**

- 同供应商、不同区域/可用区（成本低，操作简单）；
- 第二家 EU 供应商（隔离供应商风险，但需要第二套凭据和账单）。

**Q3（若选 A–D）：TLS 由谁终结？**

- 主机上的 Caddy/Nginx + Let's Encrypt（零额外费用，单点）；
- 云 Load Balancer + 托管证书（多一个组件和费用，健康检查更标准）。

**Q4（若选 A–D）：最低规格取 2 vCPU / 4 GB 还是 4 vCPU / 8 GB？**

- 2/4：成本最低，适合低流量试点，但迁移、备份和并发发送余量小；
- 4/8：更稳妥，月费增加约 €15–30，仍远低于 PaaS。

## 9. 证据来源

所有链接均为外部公开页面；抓取日期 2026-12-08。价格为公开标价，最终以
供应商控制台和合同为准。

1. Hetzner Cloud 概览（区域、Docker CE、起价） —
   <https://www.hetzner.com/cloud/>
2. Hetzner Cost-Optimized 规格与价格（CX23/CX33/CX43） —
   <https://www.hetzner.com/cloud/cost-optimized>
3. Hetzner Regular Performance 规格、区域与价格（CPX22/CPX32） —
   <https://www.hetzner.com/cloud/regular-performance>
4. Hetzner Primary IPv4 价格（€0.50/月） —
   <https://docs.hetzner.com/general/infrastructure-and-availability/ipv4-pricing/>
5. Hetzner 计费 FAQ（Backup 20%、7 个槽位、快照按 GB/月） —
   <https://docs.hetzner.com/cloud/billing/faq/>
6. Hetzner Object Storage（€6.49/月，1 TB 存储 + 1 TB 出站；FSN1/NBG1/HEL1） —
   <https://www.hetzner.com/storage/object-storage>
7. Hetzner 数据保护与 DPA 说明 —
   <https://docs.hetzner.com/general/company-and-policy/data-protection-at-hetzner/>
8. Hetzner DPA（英文 PDF，§3 第三国传输） —
   <https://www.hetzner.com/AV/DPA_en.pdf>
9. Hetzner Cloud App：Prometheus + Grafana —
   <https://docs.hetzner.com/cloud/apps/list/prometheus-grafana/>
10. Hetzner Cloud Load Balancer —
    <https://www.hetzner.com/cloud/load-balancers>
11. Scaleway Virtual Instances 价格（DEV1 / BASIC3 / PLAY2） —
    <https://www.scaleway.com/en/pricing/virtual-instances/>
12. Scaleway Instances 区域与可用区（Paris / Amsterdam / Warsaw） —
    <https://www.scaleway.com/en/docs/instances/reference-content/instances-datacenters/>
13. Scaleway 合同与 DPA 下载页 —
    <https://www.scaleway.com/en/contracts/>
14. Scaleway DPA 2024（英文 PDF，第 11 条 EU 默认落盘） —
    <https://www-uploads.scaleway.com/DPA_2024_ENG_b0abb5cc26.pdf>
15. Scaleway Storage 价格（Object Storage、Block Storage、快照） —
    <https://www.scaleway.com/en/pricing/storage/>
16. Scaleway Load Balancer：添加 Let's Encrypt 证书 —
    <https://www.scaleway.com/en/docs/load-balancer/how-to/add-certificate/>
17. Scaleway Cockpit（指标、日志、Grafana、告警） —
    <https://www.scaleway.com/en/cockpit/>
18. Scaleway IP 计费说明（IPv4 计费、IPv6 更便宜/免费） —
    <https://www.scaleway.com/en/docs/ipam/reference-content/understanding-ip-billing/>
19. OVHcloud Public Cloud 区域与可用性（GRA/RBX/SBG/LIM/WAW） —
    <https://www.ovhcloud.com/en/public-cloud/regions-availability/>
20. OVHcloud 2026-10-01 价格调整（b3-8 €45、IPv4 €1.97、本地盘 €0.11/GB/月） —
    <https://blog.ovhcloud.com/en/posts/public-cloud-pricing-update-october-2026/>
21. OVHcloud Public Cloud 价格表（实例、对象存储、块存储） —
    <https://www.ovhcloud.com/en/public-cloud/prices/>
22. OVHcloud Object Storage（S3 兼容、无出站/API 费用） —
    <https://www.ovhcloud.com/en/public-cloud/object-storage/>
23. OVHcloud DPA（OVH US LLC 版本） —
    <https://us.ovhcloud.com/legal/data-processing-agreement/>
24. OVHcloud DPA（爱尔兰/EU 实体版本，PDF） —
    <https://storage.gra.cloud.ovh.net/v1/AUTH_325716a587c64897acbef9a4a4726e38/contracts/5cec77c-OVH_Data_Protection_Agreement-IE-6.2.pdf>
25. OVHcloud Load Balancer + Let's Encrypt 配置指南 —
    <https://support.us.ovhcloud.com/hc/en-us/articles/21194412563219-Configuring-a-secure-Load-Balancer-with-Let-s-Encrypt>
26. OVHcloud Public Cloud Load Balancer 产品页 —
    <https://www.ovhcloud.com/en/public-cloud/load-balancer/>
27. Fly.io Regions（ams/arn/cdg/fra） —
    <https://docs.fly.io/reference/regions>
28. Fly.io Pricing（Machines、Volumes、IPv4、egress、Managed Postgres） —
    <https://docs.fly.io/about/pricing>
29. Fly.io Compliance（DPA、SCC、DPF） —
    <https://fly.io/compliance/>
30. Fly.io Security & Compliance Questionnaire（SCC Module 2、DPF） —
    <https://fly.io/legal/security-questionnaire/>
31. Fly.io Multi-container Machines（Compose 文件不是单 VM Compose） —
    <https://fly.io/docs/machines/guides-examples/multi-container-machines/>
32. Fly.io Custom domains（Fly 托管 Let's Encrypt 证书） —
    <https://fly.io/docs/networking/custom-domain/>
33. Fly.io 社区：平台日志存储位置（data residency 讨论） —
    <https://community.fly.io/t/where-are-platform-logs-stored-for-an-nrt-app-data-residency-follow-up-to-a-closed-thread/28598>
34. Render Regions（Frankfurt 为 EU 区域） —
    <https://render.com/docs/regions>
35. Render Docker（按服务构建/拉取镜像，不支持 Compose） —
    <https://render.com/docs/docker>
36. Render Pricing（服务 US$7/月起、Postgres US$6/19、带宽超额 US$0.15/GB） —
    <https://render.com/pricing>
37. Render Data Processing Addendum —
    <https://render.com/dpa>
38. Render Privacy Policy（美国传输、SCC/DPF） —
    <https://render.com/privacy>
39. Render：Frankfurt 是唯一欧洲区域 —
    <https://render.com/articles/how-do-i-fail-over-to-another-region-if-one-goes-down>
40. Render Custom Domains（自动 TLS） —
    <https://render.com/docs/custom-domains>
