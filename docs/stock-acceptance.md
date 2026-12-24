# 库存集中验收（票08）

日期：2026-12-24。验收分支：`codex/stock-08-acceptance`，初始集成基线：`af01b2bbc605a6c4b29ebb5ba818f5b660020e14`。

## 结论与边界

**仍不可开放真实领用／归还；不宣称整个规格完成，票08不标 resolved。**

- `SELECTOR_STOCK_WRITE_ENABLED` 默认仍为 false；即使仅设 true，也不会安装经验证的 writer。
- 真实 Part-DB `SafeStockWriter` HTTP adapter **尚未实现**；没有获授权的非生产实例、写凭据和写入窗口。未访问生产、未执行真实上游写入、未推送或部署。
- 后端并发／幂等／重启测试使用受控原子 writer＋真实本地 SQLite；浏览器除演示页面／新增基础回归外以 route mock 提供 API。均不能证明 Part-DB 管理端竞争、跨入口原子性、最小权限或真实操作证据查询已验证。
- 外层 `review-standards.md` 的 Standards 1–4、`review-spec.md` 的 Spec 1–6 交由独立代理处理；本分支**不修改 `backend/app` 或 `frontend/src`**。Spec 7（真实上游／adapter）继续作为开放阻塞。
- 全套绿灯也不解除以上限制；review 修复合入之后，必须再跑本脚本，而不是复用本轮旧结果。

## 无下载、可重复入口

在本 worktree 根目录，以 PowerShell 执行（其他 worktree 可替换绝对路径）：

```powershell
$python = 'D:\Git\PartDB\.worktrees\selector-stock-movements\02\.venv\Scripts\python.exe'
$runtime = 'C:\Users\23646\.cache\codex-runtimes\codex-primary-runtime\dependencies'
# 只需首次：复用现有依赖，不 npm install、不 pip install、不下载浏览器。
if (-not (Test-Path frontend\node_modules)) {
  New-Item -ItemType Junction -Path frontend\node_modules `
    -Target D:\Git\PartDB\PartDB-Selector\frontend\node_modules | Out-Null
}
& $python scripts\run_stock_acceptance.py `
  --node "$runtime\node\bin\node.exe" `
  --playwright-module "$runtime\node\node_modules\playwright" `
  --browser 'C:\Users\23646\AppData\Local\ms-playwright\chromium-1255\chrome-win64\chrome.exe' `
  --api-port 18018 --web-port 15118
```

脚本退出码：0＝本地自动化阶段全部通过；1＝有失败或本地前置依赖不可用。真实上游始终另列 `not_run`，结果固定声明 `write_gate=blocked`、`real_partdb_verified=false`，**不因本地退出码0改变**。

输出：`.stock-acceptance/latest/report.json`、各阶段 `.log`（默认忽略，不将临时日志冒充生产证据）。JSON 记录时间、Git HEAD、可执行文件、完整命令、退出码与耗时。脚本不安装依赖，缺失即记 `not_run`；测试失败仍继续后续阶段，最后统一返回失败。

安全护栏：

| 项目 | 行为 |
| --- | --- |
| API | 独立子进程，以 `_env_file=None` 构建 Settings，只使用 demo 数据，writer／journal 均无，写入关闭；不加载生产凭据 |
| 地址 | API 与 Vite 仅监听 `127.0.0.1`，严格端口；占用时失败，不接管未知服务 |
| 环境 | 子进程清除继承的 `SELECTOR_*`、`PARTDB_*`、`VITE_*`，显式设置 loopback 代理目标 |
| 浏览器 | 共用 `tests/helpers/local-browser.cjs`；非 loopback 测试地址直接拒绝；context 阻止非本站 HTTP 请求、禁用 service worker；规格书只检查 href，不打开远端 |
| 清理 | `finally` 停止脚本自身创建的 API／Vite 进程，不停止他人服务、不删除账本 |
| 日志 | 默认仅写当前 worktree 内 `.stock-acceptance/`，不输出上游原始凭据 |

单独执行浏览器时必须先按上述方式启动本地 demo API＋Vite，并设置：

```powershell
$env:SELECTOR_TEST_URL = 'http://127.0.0.1:15118'
$env:PLAYWRIGHT_MODULE_PATH = "$runtime\node\node_modules\playwright"
$env:SELECTOR_TEST_BROWSER = 'C:\Users\23646\AppData\Local\ms-playwright\chromium-1255\chrome-win64\chrome.exe'
node --test --test-concurrency=1 --test-reporter=tap frontend\tests\*.cjs
```

`stock-pages.cjs` 和 `stock-acceptance.cjs` 的基础页面用例需要实际运行的 **Selector demo API**（不是实际 Part-DB）。其余文件通常 mock API，但仍需要本地 Vite 提供真实 DOM／Vue 交互。脚本枚举所有顶层 `frontend/tests/*.cjs`，后续 review 新文件也会进入最终重跑。

## 集中执行结果

最后集中运行：2026-12-24，受测业务基线仍为 `af01b2b`，叠加本票测试／基础设施改动；未合入独立review修复。编排器退出 **1**，没有将剩余业务失败掩盖为成功。

| 命令（工作目录默认仓库根） | 结果 | 备注 |
| --- | --- | --- |
| `$python -m pytest backend/tests scripts/tests -o addopts= -q` | **107 passed，1 warning**，5.96秒 | 包含全部后端测试和5个离线契约测试＋4个新增编排安全测试；Starlette/httpx弃用警告不作失败 |
| `$python scripts/verify_stock_contract.py` | **退出2，预期阻塞** | `write_gate=blocked`、`live_verification_performed=false`；不是写能力通过 |
| `node node_modules/vue-tsc/bin/vue-tsc.js --noEmit -p tsconfig.json`（cwd=`frontend`） | **通过** | 先前也运行现有 `.bin/vue-tsc.cmd`，通过 |
| `node node_modules/vite/bin/vite.js build`（cwd=`frontend`） | **通过**，3.35秒 | Vite 6.4.6，1654 modules；大于500KB的chunk警告保留，非本票业务扩展 |
| `node --test --test-concurrency=1 --test-reporter=tap frontend/tests/*.cjs`（脚本显式枚举全部6个文件） | **23 passed，1 failed**，117.87秒 | 24项全部执行，0 skipped／cancelled／todo；失败为 `stock-refresh.cjs:44`，等「库存可能过期」超时 |
| `$python -m compileall -q backend/app backend/tests scripts` | **通过** | 仅编译检查，不替代测试 |
| `node --check` 每个 `frontend/tests/*.cjs` 及 `frontend/tests/helpers/local-browser.cjs` | **通过** | 全部测试脚本语法 |
| `git diff --check` | **通过** | 仅有Windows LF/CRLF提醒，无空白错误 |
| 真实 Part-DB、管理端竞争、生产／受控真实adapter验收 | **未运行／阻塞** | 无授权实例／凭据；adapter缺失，不使用替身宣称真实上游已验证 |

浏览器逐文件结果：

| 文件 | 结果 |
| --- | --- |
| `search-stock-sync.cjs` | 6／6通过 |
| `stock-acceptance.cjs`（新增） | 2／2通过 |
| `stock-movements.cjs` | 6／6通过 |
| `stock-pages.cjs` | 1／1通过 |
| `stock-recovery.cjs` | 8／8通过 |
| `stock-refresh.cjs` | 0／1通过；失败保留，交独立review修复代理 |

精确可执行路径、文件列表、每阶段命令与日志由 `.stock-acceptance/latest/report.json` 保存。报告内本地全套 `local_suite_passed=false`，真实上游 `not_run`。脚本首次因GBK打印中断后已修复重跑；上表仅采用完成的集中运行。

## 首轮失败、独立修复与保留缺陷

| 项目 | 复现／定位 | 本票处理与结果 |
| --- | --- | --- |
| 后端恢复 | 全量首轮 `102 passed, 1 failed`；单跑 `test_stock_recovery.py::test_restart_same_database_shared_client_lock_and_disable_new_writes` 稳定失败；探针确认详情404，而 `/stock` 为200且含 `[501]` | 测试 transport 目录集合漏掉器件77；补目录夹具，不改业务；增加详情200断言及关闭写入后重启详情保护断言；原103例全部通过 |
| 演示页面 | `node --test frontend/tests/stock-pages.cjs`：`.stock-card__hint` 同时命中免计数提示和读取时间 | 按语义过滤提示；通过，不减弱免计数断言 |
| 恢复浏览器 | `node --test --test-name-pattern='相同余额' frontend/tests/stock-recovery.cjs`：弹窗遮罩拦截恢复按钮，30秒超时 | 先真实点击「关闭」，再点击恢复；不 force-click；按 pending 定位，保留旧 rejected 历史；8例均通过 |
| 自动刷新 | 原始22例首轮 `17 passed, 5 failed`（包含上述4项浏览器失败）；`stock-refresh.cjs` 在503后等待「库存可能过期」超时，定向重跑再次失败 | 标准S2相关：空恢复发现推进 generation，可能作废 `/stock` 错误／正常响应。保留原测试断言与业务代码，交独立修复代理；探针增加日志后偶发通过也不视为已修复 |
| 脚本输出 | Windows GBK stdout 无法打印 Vite 的 `✓`，首次编排在 build 后抛 `UnicodeEncodeError` | 编排器显式UTF-8；重新集中执行，不将第一次中断算全套通过 |
| 新增验收2例 | 初写选择器匹配卡片多个链接、请求开始与mock计数存在时序差；未配显式代理来源时写命令403；返回搜索本身会触发一次库存同步 | 改为标题链接、等待响应；不靠错误origin证明默认关闭；默认关闭以配置/接口现有后端测试及API字段证明；离开轮询测试用完整离页以隔离正常返回同步；2例通过 |

开发期间还执行：`python -m pytest backend/tests scripts/tests -q`、`python -m pytest backend/tests scripts/tests -o addopts= -q`、`python -m pytest scripts/tests/test_run_stock_acceptance.py -o addopts= -q`；定向浏览器分别运行 `stock-pages.cjs`、`stock-refresh.cjs`、`stock-recovery.cjs` 及 `stock-acceptance.cjs`，采用相同本地环境变量。最终计数以结果表与JSON为准，不叠加重复运行次数。

## 覆盖与未验证项

| 范围 | 已执行证据 | 仍不能推出 |
| --- | --- | --- |
| 计数／0／未知／混合，多库位、同库位多记录，QTY不覆盖 | adapter/API/search测试＋demo页面／对比 | 真实测试实例数据与单位已核对 |
| 领用／归还、严格输入、指定记录、不足整次拒绝、单位、零库存归还 | 后端 movements＋浏览器 movements | 真实上游原子增减／权限已具备 |
| 同ID、重复命令、待确认持久保护、丢响应、404、重启恢复、最小流水 | movements/recovery、本地SQLite、多客户端受控交错 | Part-DB管理端跨入口并发已验证；真实上游幂等或关联证据已具备 |
| 30秒刷新、隐藏／恢复、失败旧值、输入、乱序 | refresh＋movements＋新增隐藏／离开测试 | 已知Standards／Spec观察顺序问题已修好；必须等review后最终重跑 |
| 查询返回、筛选／排序／总数／分页、完整URL／滚动、迟到响应 | backend/frontend search-stock-sync | 跨实例／新目录观察问题已经解决 |
| 既有认证、关键词、分类、参数、封装、规格书、对比 | 全后端API＋新增demo UI回归＋stock-pages | 真实反向代理部署认证／最小权限已验收 |
| 写入默认关闭、认证／同源拒绝、秘密不回传 | 后端安全测试、离线gate、demo stock API | 上游真实越权及后端独立写凭据已验收 |
| 持久化／备份 | 本地SQLite重启、事件和终态测试；现有手册描述部署持久卷 | **备份恢复演练未运行**；未提供真实部署卷／备份策略，未做真实进程强杀／磁盘故障／跨主机验证 |

## 开放前仍需检查（本轮不执行）

1. 合入独立review修复，保留本轮失败记录；在最终集成HEAD重跑上述脚本及其新增回归，不只跑单例。
2. 按 `stock-write-capabilities.md` 获得非生产授权环境、精确版本、独立最小写权限，验证两个 Selector 请求＋Part-DB 管理端竞争、模式竞争、同ID、提交丢响应、权威结果核实及重启。
3. 实现并审查真实安全 adapter，不能用 GET＋绝对 PATCH／进程锁代替跨入口原子性；确认真实单位和目标身份。
4. 配置持久绝对 journal路径、同站共享本地文件、持久卷、备份与恢复演练、精确 `SELECTOR_STOCK_PUBLIC_ORIGIN`、Basic或受信代理隔离；独立磁盘／多主机不可擅自启用。
5. 只有以上证据齐全并另获部署授权后，才能重新评估写入开关。本票不部署、不修改生产权限／数据库、不清除待确认保护。
