# 票05：单库存记录领用／归还（安全适配器接入前默认拒绝）

## 当前交付与限制

本票只交付受控业务命令、详情页交互和持久化安全底线。票01的真实上游验证仍未通过，故**不提供 Part-DB 写 HTTP 实现**；只读 `PartDBClient` 保持只有 GET，不向其添加 PATCH、POST 或自动重试写入。环境开关不能把缺失的能力变成已验证能力；默认请求明确返回 `503 stock_write_disabled`。

本次没有访问生产、调整权限、部署或创建第二份库存余额。测试适配器只证明 Selector 行为，不是 Part-DB 并发、权限或结果核实能力的证明。

## 接口

| 项目 | 约定 |
| --- | --- |
| 业务路由 | `POST /api/parts/{part_id}/stock-movements` |
| DTO | `StockMovementCommand {operation_id, record_id, direction: take/return, quantity}`，禁止额外字段 |
| 整数 | `record_id`、`quantity` 为严格正安全整数（<=9007199254740991）；拒绝浮点、字符串、布尔、0、负数 |
| 返回 | `StockMovementResult` 原命令身份、`status`、固定 `code/message`、时间、可确认的发生位置／前后数量、独立 `stock` 观察 |
| 状态 | `200 succeeded`：操作已确认；`200 rejected`：明确未执行；`202 pending`：处理中／未知，不重发 |
| 幂等冲突 | 同标识不同完整命令 `409 operation_conflict`；同记录已有待确认命令 `409 record_pending` |
| 前端 | `api.submitStockMovement(partId, command)`；附带非简单命令头，不自行提供／伪造浏览器 Origin |
| 操作查询 | 留给票06；本票不注册查询／自动核实路由，不实现刷新／断线恢复 |
| 搜索同步 | 留给票07；本票不修改搜索库存、列表筛选排序与导航状态 |

库存与详情兼容新增 `stock_write_enabled`、`stock_write_reason`、`pending_record_ids`，每条库存新增 `quantity_unit: piece/unsupported/unverified`。默认 unverified；可靠单位由经验证的适配器归一化，不能因 amount 是整数就宣称是“个”。未知库存无数量按钮，明确0禁止领用但允许归还；缺失ID、不可解析数量及明确非个单位不提供数量操作。安全能力未开时，计数记录弹窗明确说明不能提交。

## 接入安全写适配器

入口为服务器代码 `create_app(settings, stock_writer=verified_writer)`。不是动态插件 URL，不接受浏览器传入上游地址、凭据、权限、库位或任意 PATCH 字段。

配置：

| 配置 | 要求 |
| --- | --- |
| `SELECTOR_STOCK_WRITE_ENABLED` | 默认 false；单独 true 仍关闭 |
| `SELECTOR_STOCK_JOURNAL_PATH` | 持久化 SQLite 绝对路径，父目录须已存在并可写；禁止 `:memory:`、临时文件及网络文件系统 |
| `SELECTOR_STOCK_PUBLIC_ORIGIN` | 精确公开来源（scheme、hostname、port），不含路径／查询／凭据；不能信任任意客户端转发头 |

`SafeStockWriter` 在 `backend/app/movements.py` 定义：

| 方法 | 强制契约 |
| --- | --- |
| `read_target(record_id)` | 权威实时对象：所属器件、稳定记录、当前位置、经过验证的个单位、计数模式、可靠数量、版本；不取目录缓存 |
| `execute(part_id, command, expected)` | 原子核对完整 expected，包括所属器件、单位、模式、位置、版本及余额；全量一次加减，禁止负库存、部分执行、跨记录补扣、未知模式覆盖和并发丢失更新；需涵盖 Part-DB 管理端等所有入口 |
| `lookup(operation_id)` | 仅供06核实本次操作的权威证据，不靠当前余额、余额差或时间推断；05不调用 |

适配器的 `VerifiedStockCapabilities` 必须包含非生产真实证据引用，并确认原子目标／模式／单位／余额验证、外部写并发保护、持久操作标识、权威查询和最小权限。该声明不是自动验证器；维护者仍必须完成票01受控实例验证。**GET 后用绝对 amount PATCH 以及进程内互斥均不满足契约。**

`StockWriteReceipt` 必须绑定完整原命令身份。终态必须携带操作级权威证据；成功须给出实际发生时的位置，前后数量仅填写能证明的整数。命令不匹配、无证据、数量矛盾、超时或异常一律保持 pending。适配器不得把写异常转换成未经证明的未执行，不得沿用只读请求重试策略。原始异常、响应、凭据不向用户或日志透传。

## 持久化／恢复底线

SQLite `stock_operations` 保存完整规范命令和最新操作状态；`stock_events` 追加最小状态流水。唯一 operation_id 保证同标识同命令不再执行；pending record_id 部分唯一索引保证并发客户端对同记录不能再提交数量命令。

1. 先通过 `BEGIN IMMEDIATE` 认领并以 FULL 同步提交 pending，再允许上游写。
2. 相同命令重传只返回持久状态，永不重放；相同标识不同命令拒绝。
3. 写结果明确才持久化终态；任何不明情况、进程崩溃或最终保存失败保留预先提交的 pending。
4. 重启继续使用同一个数据库文件，保护仍有效。不能删库、换路径或手工清锁来“恢复”。
5. 所有同站 Selector 进程必须共享同一个本地持久文件；当前单 worker 部署不变。本票不增加容器配置／部署，现有 Compose 仍默认关闭写入；将来受控启用前必须专门配置持久卷。**独立磁盘／多主机不由本票 SQLite 方案支持，不得各建文件开放写入。**
6. 本地锁不能阻止 Part-DB 管理端的变更，也不能替代上游原子保护。

06可复用 `StockMovementService.get`、`StockJournal.get/save/pending_records`，对查得的原命令核对权威 lookup 回执后更新 pending；不得另建账本、推断余额或重放 execute。本票没有定时核实或自动补偿。完整跨断线／刷新／恢复体验留给06。

## 页面结果与观察顺序

- 每次确认绑定稳定记录及不可变命令，不使用列表下标／位置字符串定位。
- 正常库存刷新保留弹窗及输入；未发送时模式／单位变化停止提交；已发送后仍按本次结果处理。
- 本人确认成功后关闭弹窗并更新服务端返回库存；未确认前不乐观加减。
- 成功但余额读取失败仍是成功。受影响记录和汇总数量标为未核实，不用旧值±申请量造精确数；其他记录不会被擅自改数。
- 写入前发出的库存响应被前端请求代际屏障拦截；后端用现有库存观察锁和递增 revision 排序本地读。后续可靠刷新仍能显示合法归还／管理员变更，不采用数字单向保护。
- 网络断线、不明5xx或 pending 不作为可立即重试的普通失败，同记录禁用新命令；操作关联标识保留在本次弹窗。跨页面恢复由06补齐。

## 安全

沿用现有 Basic／受信代理认证（代理模式后端不得公开暴露）。写命令额外要求精确同源 `Origin`、`X-Selector-Stock-Command: 1`，拒绝跨站／同站非同源 Fetch Metadata；不新增宽松 CORS，不从任意 Host／X-Forwarded-* 授权已启用的写入。后端仍核对记录所属、单位和模式；前端禁用按钮不是授权。

## 本票测试及集中验证

| 文件／检查 | 覆盖范围 |
| --- | --- |
| `backend/tests/test_stock_movements.py` | API成功、归零／归还、多记录、严格输入、伪造目标、实时不足、模式／单位／位置竞争、并发去重、重启持久保护、读失败保持成功、错误回执、认证／来源与默认关闭；受控原子替身，不是上游证明 |
| `frontend/tests/stock-movements.cjs` | 弹窗定位、严格输入、0仅归还、未知／非个单位、输入保留、未发送／已发送时模式变化、明确拒绝、待确认不重发、成功后读失败及旧响应保护 |
| 快速检查 | Python compileall、前端 vue-tsc＋Vite build、Node脚本语法及 git diff --check |

按用户要求，本票暂不运行完整后端／浏览器测试，也不安装缺失依赖。集中验收时应执行本票新增测试、原有全套测试及票01真实受控实例验证；全部完成且另行授权前不得部署或开放生产写入。
