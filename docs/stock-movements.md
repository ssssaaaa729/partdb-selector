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


## 票07：返回搜索时同步与导航恢复

- 不新增写入口、DTO或列表轮询。进入详情时由 router 记下访问器件；返回搜索先实时读取本次访问器件的 `/stock`，再请求现有 `/parts/search`。失败待同步器件保留，允许用户手动重新同步。
- `CatalogService` 在搜索筛选／排序／计数／分页之前合并已串行化的详情库存观察。目录集合没有可证明逐器件先后顺序的上游版本，因此无论目录响应先后，都不能覆盖详情已确认库存；后续有序 `/stock` 读取可以合法增减数量及改变计数方式。该屏障不是上游并发锁／操作结果证据。
- 写入后余额未核实继续采用05的不可确认数量，不复活目录旧余额；已确认的免计数兄弟记录仍保留。读取失败保留最近库存观察并让搜索响应标 `stale`；首次读取失败则保留目录值并标陈旧，不伪造0。
- 分页在**服务端**根据最新筛选总数钳制，空结果为第1页；客户端使用响应中的 `page`／`page_size`，不对当前页做本地筛选／重排。
- URL 保存关键词、分类、封装、参数草稿的有效字段、库存筛选、排序、页码和页大小；保留原有旧URL默认值。router 为详情原有 `/search` 返回链接恢复原搜索URL，浏览器后退也可恢复。内存缓存最多12次查询的结果／滚动位置；列表重绘后尽量恢复滚动，页数收缩时由浏览器自然钳制高度。
- `frontend/src/stores/stockSync.ts` 是前端独立共享观察桥：接受05的 `PartStock.stock_revision`，不靠数量大小判断先后。`PartDetailView.vue` 仅追加4行接线（导入、已接受库存、初始详情、余额未核实），06合并时保留这些调用即可；不介入其操作核实状态机。
- 搜索请求、分类参数请求和导航各有代际屏障；离开列表后迟到响应不能改写路由／缓存。同步中保留卡片；失败时保留详情新库存和旧结果，并明确提示筛选／排序／总数可能陈旧，不改判已成功的操作。

### 07 集中验收入口（本票尚未运行）

| 入口 | 覆盖 |
| --- | --- |
| `backend/tests/test_search_stock_sync.py` | 完整API + 05受控原子替身；归零移出、归还恢复、混合零库存保留、跨页排序、页码收缩、迟到目录快照、真实后续增减／模式变化、读取失败／余额未核实 |
| `backend/tests/test_stock_search.py` | 原03稳定排序／筛选回归；更新越界页语义，新增空结果／超范围页码钳制 |
| `frontend/tests/search-stock-sync.cjs` | 详情操作返回、链接及浏览器后退的完整查询／滚动恢复、跨页变位／钳制、失败保新库存／旧结果、旧查询迟到、不做列表持续轮询／裸加减 |

集中验收可使用现有开发依赖执行 `python -m pytest backend/tests/test_search_stock_sync.py backend/tests/test_stock_search.py`；浏览器测试要求先启动Vite，然后 `node --test frontend/tests/search-stock-sync.cjs`（沿用 `SELECTOR_TEST_URL`、`PLAYWRIGHT_MODULE_PATH`、`SELECTOR_TEST_BROWSER` 配置）。上述测试都是非生产受控边界，不能替代票01的真实上游能力验证；本票只做静态检查，验收前不声明resolved。
