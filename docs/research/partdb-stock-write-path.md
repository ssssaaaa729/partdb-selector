# Part-DB 2.21.2 真实库存写入路径研究

研究日期：2026-12-24。性质：本地证据及官方固定源码的静态研究，**不是生产能力认证或真实 PHP／数据库集成测试**。由主代理收束研究范围，以已确认信息交付；用户并未要求停止研究。

> **实施状态更新（2026-12-24 晚些时候）**：用户已明确授权本地扩展。该提案现已在本地 Part-DB 源码副本落地（操作表、原子服务、Selector 专用 API、Part/PartLot 乐观版本、REST/MCP/表单旧版本保护），Selector 也已新增 `backend/app/partdb_stock.py::PartDBStockWriter`。下方第 2–6 节保留原研究与提案证据，不再表示“尚未实现”；但**真实生产验证和部署授权仍未取得**，默认写入开关保持关闭。

## 1. 立即可用的决策

| 问题 | 结论 |
| --- | --- |
| 本地最后已知真实版本 | **2.21.2**：`docs/api-verification.md:3–15` 记录 2026-12-16 的 `/api/info` 返回；`docs/samples/info.json:5` 一致。仅是本地最后已知记录，**没有核实当前线上版本**。 |
| 原生 2.21.2 能否直接满足 `SafeStockWriter` | **不能**。有绝对数量 PATCH，也有 MCP withdraw/add，但所查执行路径缺少满足本需求的并发条件保护、持久化操作去重及按客户端操作 ID 精确核实结果的契约。[S1][S2][S3][S4][S5] |
| 能否现在做安全生产 writer | 不能将 Protocol、mock、GET 后计算余额再 PATCH，或 MCP helper 调用包装成已验证的生产适配器。真实只读 HTTP 接入与安全写入资格是两件事。 |
| 最小落地替代 | **需要用户明确授权的上游扩展**：统一事务／并发保护、完整 expected 校验、唯一 operation ID 与结果同事务持久化、只读精确 lookup；其他库存写入口也须纳入保护。仅 Selector 加锁或只加一个新端点不够。详见第 6 节。 |
| 票与门禁 | 本报告没有解除票 01／05 的阻塞，没有修改规格、权限、配置或写入开关。 |

### 证据及操作边界

- 先读外层 `AGENTS.md`、`GLOSSARY.md`、`docs/agents/{issue-tracker,triage-labels,domain}.md`、`.scratch/selector-stock-movements/spec.md`、相关票 01／05／06、既有研究及本地 `SafeStockWriter`。
- 调用 `web.run` 查询／打开官方 Part-DB 源码及官方仓库中的 MCP 文档；不使用第三方解读。部分检索／页面返回空，不把空结果当能力不存在的证明。关键静态结论以官方 Git 对象和以下永久源码链接交叉核对。
- 本文只采用主代理已核对的固定源码证据；不将未经确认的嵌套研究子任务或其结论记为已采用。
- 克隆前确认 `D:\Git\PartDB\.scratch\partdb-upstream` 不存在，随后仅在此获准位置克隆公开官方仓库，检出 `v2.21.2`；未改用户现有业务代码。
- 未连接用户生产域名、IP、API；未读取真实 token 或 `.env`；未生产写入、部署、启动 Docker、运行测试或声称 PHP／数据库实测通过。
- Docker engine 未启动、PHP／Composer 不在已知路径，是此前主代理在本地实测得到的环境边界，**不是用户补充**；本次文档收尾未重复环境检查，也不据此声称 PHP／数据库集成测试通过。

## 2. 本地版本证据，不混淆 API 文档版本与应用版本

| 证据 | 内容与解释 |
| --- | --- |
| `docs/api-verification.md:3–15` | 2026-12-16 的历史只读验证记录明确应用版本 2.21.2，含 `/api/info` 结果；比手册中可漂移的 `latest` 更具体。 |
| `docs/samples/info.json:1–5` | 归档 `/api/info` 的 `version` 为 `2.21.2`；本轮未再访问服务。 |
| `docs/partdb-openapi-2.21.2.json` | 本轮实际 SHA-256：`CC3462C9410E9CBE68B348415AE37FDE736AA110165A04E95B3DFAB44AA8F0E1`。`info.version` 实为 `0.1.0`，**不是**应用版本；官方 API 配置也写 `0.1.0`。[S6] |
| 既有研究的哈希 | 外层 `stock-write-capabilities-research.md` 写的是 `5036153c…`，与当前文件不同。原因未调查，不能继续引用旧哈希指代本轮文件，也不能据此断言文件损坏。 |
| 用户仓库基线 | 开始研究时 HEAD 为 `c7d27a940fb44ca0849c9b45ac404b916d2f73fd`，工作区干净。 |
| 官方应用源码 | `v2.21.2` → `04aeda78ac8cc0fa5de07dc6e96d27945ff4f043`；该提交日期为 2026-11-23。[S0] |

本地归档只列 `/api/part_lots` 的 GET／POST 和 `/api/part_lots/{id}` 的 GET／DELETE／PATCH；未列 withdraw/add REST action。`PATCH` 位于归档第 16164 行，其声明参数只有路径 `id`，响应包括 200／400／403／404／422。**这只能说明归档契约，不足以独立证明运行时并发行为，更不能排除 MCP。**

## 3. 2.21.2 真实执行路径

| 入口 | 固定源码确认的路径 | 对本需求的影响 |
| --- | --- | --- |
| REST 批次 PATCH | `PartLot` 声明普通 `Patch(security: is_granted("edit", object))`，未指定专用库存 processor；`amount`、`instock_unknown`、位置等是可写字段。`setAmount()` 设置绝对值，传 null 会切未知状态。[S1][S7] | 不是按 N 增减，也没有从该声明得到 expected/CAS 语义。不能凭客户端发送 `If-Match` 就声称条件更新生效。 |
| MCP withdraw | `Part.php` 在 **该固定 tag** 已注册 `withdraw_part_stock`；processor 解析 lot、鉴权、取时间和 Part，调用 helper，再 `flush()`，返回 Part。[S8][S3] | 工具存在由固定版本源码确认，不是从当前文档反推。返回的是 Part，不是绑定客户端命令的持久回执。 |
| MCP add | 同样注册 `add_part_stock`；processor 调用相同 helper 的 `add()`，然后 `flush()`，返回 Part。[S8][S9] | 有增量业务语义，不等于数据库级并发安全、幂等或结果核实。 |
| MCP stocktake | 同 tag 注册 `stocktake_part_lot`，processor 调用 helper 的 `stocktake()` 后 flush；helper 设置已知绝对量、清除未知标记并生成盘点日志。[S8][S10][S11] | 属盘点，不是本项目领用／归还的替代；不能借此改变免计数语义。 |
| 管理端领用／增加／移动 | 类前缀 `/part`；`POST /part/{id}/add_withdraw` 读取 lot、校验器件所属关系和 CSRF，按 action 鉴权后调用同一个 helper，最后 flush 并重定向。[S12] | 与 MCP 复用业务 helper，但 **复用 helper 本身不构成跨入口并发保护**。它也不是独立 token REST action。 |
| 管理端盘点 | `POST /part/{id}/stocktake` 校验 lot 所属及权限，调用 helper，flush 后重定向。[S13] | 同样不是操作 ID 回执接口。 |
| 管理端普通编辑 | `/part/{id}/edit` → `renderPartForm()` → 表单绑定实体 → persist／flush；库存表单可填写 amount、unknown 和位置。[S14][S15] | 不能假设所有库存改动都经过 withdraw/add helper；直接编辑也属于必须覆盖的写入口。 |

### helper 做了什么、没证明什么

`withdraw()` 校验正数、按计量规则取整、拒绝不可领用／数量未知的 lot、检查当前实体数量足够，然后 `oldAmount - amount` 设置实体；`add()` 类似执行 `oldAmount + amount`。随后建立库存变动日志并交给 EventLogger；helper 注释明确不自行 flush。[S2]

| 安全项 | 已确认 / 未证实 |
| --- | --- |
| 原子业务读取—校验—增减 | **不满足所需保护**：所查 2.21.2 helper／MCP／管理端路径未包围读校验过程加行锁或 CAS。两个请求都读到 10，各领用 3，都写 7 的丢失更新交错是该路径允许的风险推导，**不是本轮执行过的实验**。[S2][S3][S12] |
| 数据库事务 | **不能表述为“完全没有事务”**。锁定依赖 Doctrine ORM 3.8.0 的 `UnitOfWork::commit()` 包含 beginTransaction／更新／commit；flush 的提交事务不等于将更早的读取与余额校验也纳入锁保护。[S16] |
| 乐观锁 | `PartLot`、基类及其时间 trait 的所查映射未见 `ORM\Version`；`lastModified` 是更新时间回调，不是等价的 CAS 版本。[S1][S17][S18] |
| If-Match | 本地 PATCH 契约未声明该请求头／412；所查项目源码没有找到库存条件写实现。框架、反向代理或目标部署是否另行扩展，**未证实**。不能据可能的缓存 ETag 推论写入前置条件有效。[S1][S6] |
| 所属／模式／位置／单位竞争 | helper 的校验基于已加载对象；未证明校验后、最终提交前这些属性变化会使旧命令原子拒绝。`useFloatAmount()` 与“按个”也不是同一概念，不能把所有整数计量单位当作个。[S2][S7] |
| 跨入口安全 | 管理端和 MCP 的 helper 调用未锁；PATCH／普通编辑还可走绝对字段更新。因此 Selector 本地锁不能覆盖管理员、其他客户端及其他进程。[S1][S12][S14] |

## 4. 日志关联、去重、未知结果 lookup

| 对象 | 2.21.2 已确认事实 | 能否直接满足核实契约 |
| --- | --- | --- |
| 库存变动日志 | `PartStockChangedLogEntry` 以 lot 为 target；extra 存类型 t、前量 o、后量 n、器件总量 p、可选备注 c、实际动作时间 a；移动另存目标 m。备注被截断到最大长度。[S19] | 有审计材料，但不是客户端操作唯一键，也不能由余额差反推本次结果。 |
| 日志自身 ID／target ID | 日志继承实体自增 ID，target_id／target_type 标识被改库存对象，不是客户端 operation ID。[S18][S20] | 已收到准确日志 ID 时可作为审计参考；原生调用未提供本契约要求的操作回执绑定。 |
| request_id | 日志含普通索引；`RequestContextHelper` 在服务端生成 UUID v7，EventLogger 写入同请求日志。[S20][S21][S22] | 不是调用者可指定并幂等重用的键；重试可产生新 request_id。所查路径未见通过响应回传并提供专用查询的闭环。 |
| transaction_id | 字段及普通索引存在，但源码明确“目前未自动填充，预留未来使用”；项目代码查到 setter 定义，没有库存路径填充。[S20] | **有这个字段不等于事务操作 API，更不等于去重表。** |
| 原生请求去重 | withdraw/add DTO 只有 lotId、amount、comment、timestamp，withdraw 另有 deleteLotIfEmpty；工具元数据标为 `idempotentHint: false`。[S4][S5][S8] | 未发现持久唯一操作键／同键异参冲突契约；调用重放可能再次增减。MCP 协议请求 ID 也不等于库存幂等键。 |
| 日志持久性 | EventLogger 按级别和白／黑名单决定是否 persist；会有不记日志的分支。[S22] | 普通可筛选／可清理审计日志不能充当不可缺失的业务操作结果账。 |
| 查询入口 | 所查日志入口是 `/log/`、`/log/{id}/details` 等管理页面；本地 OpenAPI 未列日志／按操作 ID 查询资源。[S23] | **没有找到可以直接接入 `lookup(operation_id)` 的原生精确查询契约**；不是声称数据库里没有历史。 |

即使把 operation ID 填进 comment，也没有唯一约束、同键异参拒绝和原子“查重再写”；备注还会截断。根据时间／数量／用户搜索日志最多辅助人工调查。对于超时或回包丢失，**查当前余额不能判成功，查不到日志也不能判明确未执行**。

## 5. 已查到的新版本事实（停止拓展，不作为升级建议）

官方 release API 在本轮返回最新稳定版 `v2.22.4`，发布时间 `2026-12-23T18:06:09Z`，draft／prerelease 均为 false；tag 对应 `d15df91a4e83cd07354b948a6ba1851db1944330`。[N0]

| 已确认变化 | 仍然不能推出 |
| --- | --- |
| `lockLots()`／`withLockedLots()`：在事务内按 ID 锁定并重读 lot；repository 使用 `PESSIMISTIC_WRITE` 与 `HINT_REFRESH`；TransactionHelper 包含 begin／flush／commit／rollback。[N1][N2][N3] | 不能回填为 2.21.2 已有能力。 |
| 新版 MCP withdraw/add/stocktake processors 调用 `withLockedLots()`；管理端相关动作也改用锁事务包装。[N4][N5][N6] | 不能推论普通 REST PATCH、普通编辑和所有其他入口都已获得完整 expected/CAS 保障。 |
| 新版普通编辑流程仍可看到 persist／flush，PartLot PATCH 仍为普通资源声明。[N7][N8] | 本轮没有证明升级就能满足客户端幂等、精确 lookup、跨全部入口的完整安全契约。停止进一步调查后，这些未完成项目保留“未证实”。 |

**没有授权升级或修改 Part-DB。** 新版只能说明已有可参考的锁事务基础，不能作为解除写门禁的结论。

## 6. 可落地的最小上游扩展设计（提案，尚不存在，需用户授权）

以下为授权前的原提案与验收门槛（历史基线）；后续实现状态见本文顶部更新，仍不连接生产。

本地 `backend/app/movements.py:69–86` 要求 `read_target()`、`execute(..., expected)`、`lookup(operation_id)`；execute 必须原子校验完整目标并绑定结果。以下是满足该接口的最小能力集合，不是假装原生接口，也不改本次规格。

### 6.1 最小能力与入口

| 组件 | 最小设计 |
| --- | --- |
| 目标读取 | 沿用真实 Part／PartLot 读取，但返回可验证版本／完整 target fingerprint：lot、所属 Part、位置、计数状态、单位标识与语义、数量。不能用秒级 lastModified 或展示标签作强版本。 |
| 新写端点（拟议） | 例如 `POST /api/selector-stock-operations`，接收稳定 operation_id、part_id、record_id、direction、严格正整数 quantity、expected。**此端点目前不存在**。不接收上游 URL、任意 PATCH 或改库位命令。 |
| 数据库内结果记录 | 新增操作记录，唯一键至少覆盖调用方命名空间＋operation_id，保存规范化命令身份、终态／原因、前后量、位置快照、时间、变更版本和关联审计 ID。它记录操作证据，**不是第二份库存余额**。 |
| 写入事务 | 处理唯一操作键竞争；同键同参返回原结果，同键异参冲突。按固定顺序锁定并重读 lot 及影响资格的关联数据，重新鉴权，校验完整 expected、按个计数、非未知、非负与整数范围，然后增减。库存变更与结果终态必须在同一个数据库事务提交；失败一并回滚。业务拒绝也保存可查询的幂等结果。 |
| 精确查询（拟议） | 例如 `GET /api/selector-stock-operations/{operation_id}`，严格按该调用方／操作身份读取持久结果并返回与 execute 一致的回执；不通过余额推断。**此端点目前不存在**。 |
| 返回格式 | 绑定原命令身份，含 succeeded／rejected／pending、固定业务代码、权威 evidence_reference，成功含前后量和当时位置；可独立返回当前库存，但不能把当前库存当操作证据。 |
| 权限 | 独立服务端凭据；仅所需读取及对应 withdraw/add 权限，MCP 路径另有 API/MCP 权限、编辑 scope 和全局编辑开关。[S24] 实际最小权限仍须受控实例验证，不要求或读取管理员 token。 |

### 6.2 跨入口是必需项，不可用“新接口带行锁”代替

- **只锁新端点不够**：旧 PATCH／管理端可能先读取旧数，待锁释放后再把旧绝对值写回。
- 最小可审查路径：将所有会改数量、未知状态、所属、位置／单位资格的受支持入口纳入同一规则。增量动作统一锁内重读；绝对修改带强 expected revision，冲突即拒绝。需要覆盖普通表单、REST 批次／嵌套编辑、MCP、相关批量操作等；不能只改 withdraw/add helper。
- 管理表单要携带用户看到的 revision；REST 写要求有效前置条件。仅在 POST 时新加载当前实体、再无条件绑定旧表单数值，仍不能防止过期页面覆盖。
- 实体级乐观版本可作为横跨 ORM 入口的补充，但关联单位／所属变化也必须进入校验边界；只给 lot 加字段不能自动保护父对象的单位变化。未纳入规则的入口须由维护者明确限制，而不是声称已安全。
- 如果用户不授权上游改动，结论就是保留只读及写入关闭；不能用 Selector 单进程锁、反向代理排队或备注搜索降级替代。

### 6.3 超时、lookup 与迟到请求

| 场景 | 必须采用的语义 |
| --- | --- |
| DB 已提交但回包丢失 | lookup 用原 operation_id 读到持久终态；绝不重新扣／加。 |
| 请求仍在执行或提交不可判定 | 维持 pending，不自动再次 execute。 |
| lookup 没找到记录 | **不能直接判 rejected**：迟到请求可能尚未登记。仍为未证实／pending；若需要终结为“未执行”，须额外有与执行登记互斥的取消／拒绝 tombstone 协议或等价证明。 |
| 同键重传／服务重启 | 原操作键及结果不能因内存丢失、日志轮转或重启丢失；本地 journal 只保护 Selector 一侧，不能独自证明上游写结果。 |

### 6.4 授权之后才可验证的门槛

在明确授权的非生产实例上，再验证：两个 Selector 请求与管理端交错、库存不足和模式／位置／单位竞争、同键并发及异参、提交后丢包、迟到请求、事务回滚、重启恢复、最小权限、浮点存储与安全整数范围。**本轮没有运行这些验证，不勾选验收、不解除门禁、不部署。**

## 7. 固定官方来源索引

下列链接均为 primary。`S*` 固定在 2.21.2 commit，`N*` 固定在 2.22.4 commit；可变 release 查询只用于本轮“最新”定位。源码行号来自本地相同 Git 对象。

[S0]: https://github.com/Part-DB/Part-DB-server/commit/04aeda78ac8cc0fa5de07dc6e96d27945ff4f043 "v2.21.2 精确提交"
[S1]: https://github.com/Part-DB/Part-DB-server/blob/04aeda78ac8cc0fa5de07dc6e96d27945ff4f043/src/Entity/Parts/PartLot.php#L61-L160 "批次资源、字段和权限"
[S2]: https://github.com/Part-DB/Part-DB-server/blob/04aeda78ac8cc0fa5de07dc6e96d27945ff4f043/src/Services/Parts/PartLotWithdrawAddHelper.php#L19-L140 "withdraw/add 读改写、校验、日志"
[S3]: https://github.com/Part-DB/Part-DB-server/blob/04aeda78ac8cc0fa5de07dc6e96d27945ff4f043/src/State/Mcp/WithdrawPartStockProcessor.php#L48-L65 "withdraw processor"
[S4]: https://github.com/Part-DB/Part-DB-server/blob/04aeda78ac8cc0fa5de07dc6e96d27945ff4f043/src/Mcp/DTO/WithdrawPartStockInput.php#L27-L42 "withdraw 输入"
[S5]: https://github.com/Part-DB/Part-DB-server/blob/04aeda78ac8cc0fa5de07dc6e96d27945ff4f043/src/Mcp/DTO/AddPartStockInput.php#L27-L41 "add 输入"
[S6]: https://github.com/Part-DB/Part-DB-server/blob/04aeda78ac8cc0fa5de07dc6e96d27945ff4f043/config/packages/api_platform.yaml#L1-L48 "API 文档版本与配置"
[S7]: https://github.com/Part-DB/Part-DB-server/blob/04aeda78ac8cc0fa5de07dc6e96d27945ff4f043/src/Entity/Parts/PartLot.php#L297-L340 "未知状态及数量 setter"
[S8]: https://github.com/Part-DB/Part-DB-server/blob/04aeda78ac8cc0fa5de07dc6e96d27945ff4f043/src/Entity/Parts/Part.php#L216-L254 "固定版本 MCP 工具注册及幂等提示"
[S9]: https://github.com/Part-DB/Part-DB-server/blob/04aeda78ac8cc0fa5de07dc6e96d27945ff4f043/src/State/Mcp/AddPartStockProcessor.php#L48-L64 "add processor"
[S10]: https://github.com/Part-DB/Part-DB-server/blob/04aeda78ac8cc0fa5de07dc6e96d27945ff4f043/src/State/Mcp/StocktakePartLotProcessor.php#L48-L68 "stocktake processor"
[S11]: https://github.com/Part-DB/Part-DB-server/blob/04aeda78ac8cc0fa5de07dc6e96d27945ff4f043/src/Services/Parts/PartLotWithdrawAddHelper.php#L202-L240 "盘点 helper"
[S12]: https://github.com/Part-DB/Part-DB-server/blob/04aeda78ac8cc0fa5de07dc6e96d27945ff4f043/src/Controller/PartController.php#L743-L841 "管理端 add/withdraw/move；类路由前缀见 L80"
[S13]: https://github.com/Part-DB/Part-DB-server/blob/04aeda78ac8cc0fa5de07dc6e96d27945ff4f043/src/Controller/PartController.php#L699-L740 "管理端盘点"
[S14]: https://github.com/Part-DB/Part-DB-server/blob/04aeda78ac8cc0fa5de07dc6e96d27945ff4f043/src/Controller/PartController.php#L594-L648 "普通编辑表单绑定与 flush；edit 入口见 L210–228"
[S15]: https://github.com/Part-DB/Part-DB-server/blob/04aeda78ac8cc0fa5de07dc6e96d27945ff4f043/src/Form/Part/PartLotType.php#L57-L77 "库存位置／amount／unknown 表单"
[S16]: https://github.com/doctrine/orm/blob/243f25157055d553da52d7c4bbe73c4623dadc61/src/UnitOfWork.php#L419-L479 "Part-DB composer.lock 锁定 ORM 3.8.0 的提交事务实现"
[S17]: https://github.com/Part-DB/Part-DB-server/blob/04aeda78ac8cc0fa5de07dc6e96d27945ff4f043/src/Entity/Base/TimestampTrait.php#L34-L85 "时间戳不是乐观锁"
[S18]: https://github.com/Part-DB/Part-DB-server/blob/04aeda78ac8cc0fa5de07dc6e96d27945ff4f043/src/Entity/Base/AbstractDBElement.php#L110-L125 "实体 ID 映射"
[S19]: https://github.com/Part-DB/Part-DB-server/blob/04aeda78ac8cc0fa5de07dc6e96d27945ff4f043/src/Entity/LogSystem/PartStockChangedLogEntry.php#L28-L91 "库存日志 target 和 extra"
[S20]: https://github.com/Part-DB/Part-DB-server/blob/04aeda78ac8cc0fa5de07dc6e96d27945ff4f043/src/Entity/LogSystem/AbstractLogEntry.php#L37-L110 "request_id／预留 transaction_id／普通索引"
[S21]: https://github.com/Part-DB/Part-DB-server/blob/04aeda78ac8cc0fa5de07dc6e96d27945ff4f043/src/Services/LogSystem/RequestContextHelper.php#L47-L92 "访问方式识别和服务端 UUID"
[S22]: https://github.com/Part-DB/Part-DB-server/blob/04aeda78ac8cc0fa5de07dc6e96d27945ff4f043/src/Services/LogSystem/EventLogger.php#L65-L157 "日志 persist 与筛选"
[S23]: https://github.com/Part-DB/Part-DB-server/blob/04aeda78ac8cc0fa5de07dc6e96d27945ff4f043/src/Controller/LogController.php#L52-L128 "日志管理页面而非操作 lookup API"
[S24]: https://github.com/Part-DB/Part-DB-server/blob/04aeda78ac8cc0fa5de07dc6e96d27945ff4f043/docs/api/mcp.md#L35-L66 "固定版官方 MCP 开关与权限文档；工具说明另见 L282–292"
[N0]: https://github.com/Part-DB/Part-DB-server/releases/tag/v2.22.4 "已查询的官方稳定 release"
[N1]: https://github.com/Part-DB/Part-DB-server/blob/d15df91a4e83cd07354b948a6ba1851db1944330/src/Services/Parts/PartLotWithdrawAddHelper.php#L28-L93 "新版锁事务包装"
[N2]: https://github.com/Part-DB/Part-DB-server/blob/d15df91a4e83cd07354b948a6ba1851db1944330/src/Repository/DBElementRepository.php#L101-L144 "悲观写锁及刷新"
[N3]: https://github.com/Part-DB/Part-DB-server/blob/d15df91a4e83cd07354b948a6ba1851db1944330/src/Services/Misc/TransactionHelper.php#L37-L91 "新版显式事务"
[N4]: https://github.com/Part-DB/Part-DB-server/blob/d15df91a4e83cd07354b948a6ba1851db1944330/src/State/Mcp/WithdrawPartStockProcessor.php#L48-L67 "新版 withdraw 锁包装"
[N5]: https://github.com/Part-DB/Part-DB-server/blob/d15df91a4e83cd07354b948a6ba1851db1944330/src/State/Mcp/AddPartStockProcessor.php#L48-L67 "新版 add 锁包装"
[N6]: https://github.com/Part-DB/Part-DB-server/blob/d15df91a4e83cd07354b948a6ba1851db1944330/src/Controller/PartController.php#L730-L880 "新版管理动作锁包装"
[N7]: https://github.com/Part-DB/Part-DB-server/blob/d15df91a4e83cd07354b948a6ba1851db1944330/src/Controller/PartController.php#L603-L676 "新版普通编辑流程"
[N8]: https://github.com/Part-DB/Part-DB-server/blob/d15df91a4e83cd07354b948a6ba1851db1944330/src/Entity/Parts/PartLot.php#L65-L149 "新版普通 PATCH 资源"
