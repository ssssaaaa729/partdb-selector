# 库存集中验收与最终整合（票08）

日期：2026-12-24。集成分支：`codex/selector-stock-movements`。

> 本文前半保留 `247c18e` 的原始归档与历史结论；本地 Part-DB 扩展与真实 HTTP 适配器是在其后的单独阶段完成的，最新状态见文末“本地安全扩展联调补充”。

## 当前结论与证据范围

**本地自动化验收全绿，但真实领用／归还仍不可开放；不宣称全规格完工。**

| 项目 | 最终事实 |
| --- | --- |
| 受测代码提交 | `247c18e1282c72d40856d59a45aa48422ce98e0e`（`codex/stock-review-fixes`） |
| 合并 | 主仓库从 `a0f379af7378e17f24bfb1f2f73e1264a077f92e` 执行 `git merge --ff-only codex/stock-review-fixes`，无冲突；随后仅更新本文档 |
| 最终测试时间 | 原报告 UTC：2026-12-24 11:54:08–11:55:22 |
| 原始机器报告与日志 | 外层 `D:\Git\PartDB\.scratch\selector-stock-movements\acceptance-final\report.json` 及同目录七份日志；完整复制、逐文件 SHA-256 校验，未改写受测提交、原命令及旧路径 |
| 本次收尾验证 | 检查分支／祖先关系／工作区、`git diff --check`、证据哈希及迁移后的 Python import；按要求**未重跑整套测试** |
| 写入开关 | `SELECTOR_STOCK_WRITE_ENABLED` 默认 false；仅设 true 不会安装已验证 writer，仍须 fail-closed |
| 真实上游 | `SafeStockWriter` HTTP adapter **尚未实现**；无获授权非生产实例、最小写权限凭据与写入窗口；Part-DB 未验证 |
| 发布 | 未推送、未部署、未访问生产或执行真实上游写入 |

后端并发／幂等／重启测试使用受控原子 writer 与本地 SQLite；浏览器使用 Selector demo API 与 route mock。它们不证明 Part-DB 管理端竞争、跨入口原子性、真实权限、真实单位／目标身份或操作关联证据查询已经通过。票02／03／04仅按本地实现验收 resolved；票01／05／06／07／08继续 needs-info。

## 最终集中执行结果

下表均来自上述受测提交的原始报告／日志，不把后续文档提交伪称为已重新测试。

| 阶段 | 最终结果 | 证据与说明 |
| --- | --- | --- |
| backend + scripts | **125 passed，1 warning**；退出0 | `backend-and-scripts.log`；Starlette/httpx 弃用 warning |
| 离线写契约检查 | **按预期阻塞，退出2** | `offline-write-gate.log`；`write_gate=blocked`、`live_verification_performed=false`，不是“真实写入通过” |
| vue-tsc | **通过，退出0** | `vue-tsc.log`（成功时为空） |
| Vite build | **通过，退出0** | `vite-build.log`；保留 chunk >500 kB 警告 |
| 全部7个前端测试文件 | **29 passed，0 failed，0 skipped**；退出0 | `browser.log`；含 review 新回归及原刷新失败用例 |
| 真实 Part-DB | **not_run** | 报告明确缺授权环境／凭据，且真实 adapter 未实现 |
| 编排结论 | `local_suite_passed=true` | 同时保持 `write_gate=blocked`、`real_partdb_verified=false` |

历史记录（不作为当前结果）：票08提交 `a0f379a` 的旧报告为后端107通过、前端23通过／1失败（`stock-refresh.cjs:44` 陈旧提示超时）。review 修复后已在 `247c18e` 通过统一入口重新执行，最终结果以上表为准；旧失败原因及过程保留在外层票08 Comments／review 记录及08 worktree日志中。

## Review 修复映射

主修复 `1ccaf72d651a7aae33936ee09e53a411a277c8ea`；合并最新集成 `c491dbd024ca7219948baa4bb8986be52eace50c`；全坏刷新保留可信观察补修 `247c18e1282c72d40856d59a45aa48422ce98e0e`。详细独立记录：外层 `.scratch/selector-stock-movements/review-fix-results.md`（其中合并方向／旧命令是修复阶段历史快照，当前状态以本文和外层 map 为准）。

| 审查项 | 已交付实现及验证范围 |
| --- | --- |
| Spec S1 | 同主机 worker 共享本地 SQLite 观察屏障；源 GET 前取事务，持久序号覆盖读取和发布；拒绝不支持的多主机等拓扑；有第二进程／重启回归，不代表真实上游写入原子性 |
| Spec S2 | 搜索重验证已观察器件后再筛选／排序／分页，不让旧详情永久压住新目录；失败保留可信观察并标陈旧 |
| Spec S3 | 权威 rejected 不清旧余额；仅成功／可能发送才失效；回读失败保留可信值与时间 |
| Spec S4 | 实时不足时保留目标 `confirmed_amount`、`target_observed_at`、位置；弹窗／恢复展示该次目标实时数量，不推算全器件总量 |
| Standards S1 + Spec S5 | 只接受可排序且足够新的库存观察；旧／无 stock 成功回执不清新余额、不发布伪失效；无 stock 时请求可靠刷新 |
| Spec S6 | 成功流水要求完整身份、权威证据、前后量及一致 delta；缺任一端继续 pending／lookup，不以现余额补历史 |
| Standards S2 | 空恢复轮询不推进库存读取 generation，不作废正常刷新；修复旧 `stock-refresh.cjs:44` 失败 |
| Standards S3 | 发现与每次操作 GET 独立15秒预算、最多3 worker，防慢操作饿死后续操作；隐藏／离开取消请求但不清 pending、不重发 execute |
| Standards S4 | 部分坏库存记录不丢正常／免计数兄弟；全坏则读取失败并保留最后可信观察及时间，首次失败不造量 |
| Spec S7 | **仍阻塞**：真实 adapter、授权 Part-DB 环境及真实能力证据未交付；不以 mock／本地 SQLite 替代 |

## 不依赖任务 worktree 的可重复入口

02 的 `.venv` 已移动到外层 `D:\Git\PartDB\.scratch\selector-stock-movements\runtime-venv`；新路径 `python -c 'import pytest, pydantic'` 轻量验证成功（pytest 8.4.2、pydantic 2.14.4）。迁移不改原报告内历史路径。直接使用新解释器，不依赖可能仍含旧绝对路径的激活脚本或 console entrypoint；主仓库依赖未删除。

以下命令用于**今后主动复跑**，本次收尾未执行。工作目录为主仓库，使用其已有 `frontend/node_modules`，不需要 junction、不安装依赖、不下载浏览器：

```powershell
Set-Location -LiteralPath 'D:\Git\PartDB\PartDB-Selector'
$python = 'D:\Git\PartDB\.scratch\selector-stock-movements\runtime-venv\Scripts\python.exe'
$runtime = 'C:\Users\23646\.cache\codex-runtimes\codex-primary-runtime\dependencies'
& $python scripts\run_stock_acceptance.py `
  --node "$runtime\node\bin\node.exe" `
  --playwright-module "$runtime\node\node_modules\playwright" `
  --browser 'C:\Users\23646\AppData\Local\ms-playwright\chromium-1255\chrome-win64\chrome.exe' `
  --api-port 18018 --web-port 15118 --output .stock-acceptance/next-run
```

输出必须位于运行仓库内，不能直接指定外层归档目录。新报告需另行归档，不覆盖 `acceptance-final` 的原始受测证据。脚本退出0仅表示本地阶段通过；退出1表示失败／依赖不可用；离线契约阶段预期退出2仍算“正确阻塞”；真实上游始终另列 not_run。

| 安全护栏 | 行为 |
| --- | --- |
| API | 独立子进程用 `_env_file=None` 构建 Settings，仅 demo 数据，无 writer／journal、写入关闭 |
| 地址 | API／Vite仅监听127.0.0.1，严格端口；占用即失败，不接管未知服务 |
| 环境 | 清除继承的 `SELECTOR_*`、`PARTDB_*`、`VITE_*`，显式设置 loopback 代理目标 |
| 浏览器 | 拒绝非 loopback 测试地址；阻止非本站 HTTP、禁用 service worker；仅检查规格书 href，不访问远端 |
| 清理与日志 | finally仅停止自身进程，不停止他人服务、不删除账本、不输出上游凭据；日志不冒充生产证据 |

## 开放写入前仍须完成

1. 实现并审查真实安全 adapter；不能以 GET＋绝对 PATCH、Selector 进程锁或共享观察 SQLite 替代上游跨入口原子性。
2. 获得授权的非生产实例、精确版本、独立最小写权限和写入窗口；验证两路 Selector＋Part-DB 管理端竞争、模式竞争、同操作ID、丢响应、权威关联核实及重启恢复，并确认真实单位和目标身份。
3. 按 `stock-write-capabilities.md`、`stock-movements.md`、`deployment.md` 完成受支持单主机共享本地文件拓扑、持久绝对 journal／观察路径、卷／备份恢复演练、精确 public origin、Basic或受信代理隔离；不支持的多主机／独立磁盘不得擅自启用。
4. 收齐真实环境证据并另获部署授权后，才可重新评估写入开关；本轮不部署、不改生产权限／数据库、不清除待确认保护，也不改规格或将验收勾选改成全通过。

## 本地安全扩展联调补充（2026-12-24，后续阶段）

用户已明确授权在本地 Part-DB 源码副本实现最小安全扩展。该阶段新增了版本化 Part/PartLot、幂等操作表与原子服务、Selector 专用 API、REST/MCP/表单旧版本校验，以及 Selector 的 `backend/app/partdb_stock.py::PartDBStockWriter`。写入默认仍为关闭，未部署、未连接生产、未使用生产凭据。

| 证据 | 结果 | 边界 |
| --- | --- | --- |
| 上游本地 PHPUnit（新增与受影响路径） | 110 tests、354 assertions 通过（含版本化、Selector API、REST/MCP、库存 helper、批量与项目构建回归） | 本地 SQLite + fixtures，不等同于生产 |
| PHPStan level 5／PHP 语法／Doctrine 映射／路由 YAML／Twig linter | 全部通过 | 静态与映射验证 |
| 本地 Part-DB HTTP 进程联调 | 复核通过：目标 token `v1-1-1`；管理端 REST PATCH 抢先改为 0 后，旧 Selector 请求得到 `target_changed` 与持久化 `confirmed_amount=0`/`target_observed_at`；随后原子归还成功、同 operation_id 重传与 lookup 一致；服务重启后回执仍可查 | 仅 127.0.0.1 + 官方源码副本 + 本地 SQLite；不是获授权部署实例验收 |
| 只读权限边界 | 只读 API Token 通过真实 HTTP 写请求得到持久化 `upstream_denied` 回执，库存不变 | 生产账号映射仍需运维验证 |
| Selector 集中验收（`scripts/run_stock_acceptance.py`，独立操作页与历史记录改版后） | Python/脚本 **143 passed**；离线写门禁按预期 `blocked` 退出2；`vue-tsc` 与 Vite build 通过；7 个浏览器测试文件 **24 passed**；覆盖独立取用/归还页、绿色成功通知10秒收起、主动刷新、历史记录页、pending/window恢复与旧响应保护；报告位于 `.stock-acceptance/front-end-redesign-final2/report.json` | MockTransport 单测与本地 HTTP 联调分别列示 |
| 管理端前端浏览器用例 | 上游 `PartControllerTest` 因本地未构建 `public/build/entrypoints.json` 无法渲染页面（环境缺口）；已用 Twig/YAML linter 校验改动模板，未把该环境失败计为通过 | 仍需有前端构建资产的非生产实例复验 |

写入生产门禁仍保持关闭：尚缺经批准的非生产部署实例、最小权限凭据映射、管理端交错并发与丢响应实测、数据库迁移演练以及部署授权。
