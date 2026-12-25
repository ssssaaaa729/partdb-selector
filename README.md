# PartDB Selector · 元器件查询与选型平台

面向实验室成员的独立只读电子元器件查询与参数化选型网站，以现有 Part-DB 为唯一库存数据源。  
技术栈：Vue 3 + TypeScript + Element Plus / Python + FastAPI + HTTPX / JSON 参数字典 / Docker Compose。

## 当前状态（2026-12-16）

- 已搭好可运行的本地垂直原型：首页、器件查询、动态参数筛选、器件详情、多器件对比、Part-DB 跳转入口。
- 已读取实时 OpenAPI 与真实响应：Part-DB 2.21.2，分类 36、封装 50、器件 0、库位 0。
- 后端已通过真实只读 GET 验证（分类、封装、参数定义、分页、权限错误/404 路径）；详细记录见 [docs/api-verification.md](docs/api-verification.md)。
- 本次验证暂时使用现有自动化令牌执行 GET；正式部署需换成管理员提供的独立只读账号与只读 Token。
- **尚未接入真实器件数据**：Part-DB 目前 parts=0，因此器件级字段用 OpenAPI + 部分真实参数响应验证，待器件导入后再做一次真实零件回归。
- 未修改现有 Part-DB 的服务、数据库、账号权限、反代或服务器配置。
- 提供 `SELECTOR_DEMO_MODE=true` 本地演示模式（12 个虚构器件，仅用于看页面，不代表真实库存）。
- 本地验证：后端 16 项测试通过；前端 `npm run build` 通过；演示模式用无头 Chrome 实际打开首页、查询页、详情页并生成截图（见下）。
- 给朋友的服务器/反代交接说明见 [给朋友的现状说明.md](给朋友的现状说明.md)。

## 预览截图（演示模式）

首页：

![首页](docs/screenshots/home.png)

器件查询与动态参数筛选（演示数据，类目=运算放大器）：

![器件查询](docs/screenshots/search-category.png)

器件详情：

![器件详情](docs/screenshots/detail.png)

> 这些截图由本地演示模式 + 无头 Chrome 实际渲染生成；真实模式需等 Part-DB 器件录入和只读 Token 就绪。

## 目录

```text
PartDB-Selector/
├─ backend/               FastAPI + HTTPX 服务
│  ├─ app/                配置、只读客户端、适配层、服务、路由
│  ├─ tests/              适配与 API 测试
│  └─ requirements*.txt
├─ frontend/              Vue 3 + TS + Element Plus
│  ├─ public/assets/      flower-loader-v2.svg、logo-flower.png
│  └─ src/                页面、组件、API 客户端、样式
├─ docs/                  OpenAPI 证据、实际响应样例、验证/部署说明
├─ scripts/               verify_partdb.py 等
├─ docker-compose.yml
├─ .env.example
└─ README.md
```

## 快速本地预览（演示模式）

要求：Python 3.12+、Node.js 20+。

### 1. 后端

```powershell
# 在项目根目录
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend\requirements-dev.txt
```

复制 `.env.example` 为 `.env`，在本地预览时先设置：

```dotenv
SELECTOR_DEMO_MODE=true
SELECTOR_BASIC_USER=lab-member
SELECTOR_BASIC_PASSWORD=change-this
```

启动后端：

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload --port 8000
```

后端健康检查：http://127.0.0.1:8000/api/healthz

### 2. 前端

```powershell
cd frontend
npm install
npm run dev
```

打开 http://localhost:5173 。浏览器会弹出 Basic Auth 登录框，输入 `SELECTOR_BASIC_USER` / `SELECTOR_BASIC_PASSWORD`。  
Vite 会把 `/api` 代理到 `http://127.0.0.1:8000`。

> 如果浏览器没有弹出登录框，直接访问一次 http://127.0.0.1:8000/api/meta 触发认证，再回到页面刷新。

### 3. 临时直连预览（免登录，演示数据）

仅用于本机或可信的 Tailscale 网络快速看页面，数据固定为演示数据。

后端（PowerShell 单独一个窗口）：

```powershell
$env:SELECTOR_DEMO_MODE='true'
$env:SELECTOR_AUTH_MODE='proxy'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --port 8000
```

前端（另一个窗口）：

```powershell
cd frontend
npm run build
npm run preview -- --host 0.0.0.0 --port 8080
```

打开 http://localhost:8080/ ，或本机 Tailscale 地址 http://laptop-osfhv1vq.tailc3a177.ts.net:8080/ 。Vite 预览会把 `/api` 代理到 8000；当前配置的 `allowedHosts` 包含 `laptop-osfhv1vq.tailc3a177.ts.net` 与 `.tailc3a177.ts.net`。`SELECTOR_AUTH_MODE=proxy` 只用于这个直连预览，正式部署按反代是否做成员鉴权来配置。

### 4. 关闭演示模式，接真实 Part-DB

在 `.env` 中设置：

```dotenv
SELECTOR_DEMO_MODE=false
PARTDB_BASE_URL=https://microelec-lab.duckdns.org
PARTDB_PUBLIC_URL=https://microelec-lab.duckdns.org
PARTDB_READONLY_TOKEN=只读账号的Token
# 或 PARTDB_TOKEN_FILE=...
```

Part-DB 是唯一权威库存来源；查询链路保持只读，没有任意转发 Part-DB API 的代理。可选的本地库存写入扩展由服务端显式注入 `PartDBStockWriter`，默认关闭，详见 `docs/stock-movements.md`。

## Docker Compose

```bash
cp .env.example .env
# 填好只读令牌、站点 Basic Auth 口令等
docker compose up -d --build
```

- 默认访问：http://localhost:8080（`SELECTOR_PORT` 可改）。
- Compose 默认把前端发布在 `127.0.0.1:${SELECTOR_PORT:-8080}`，供同机反向代理转发；如果反代在另一台机器，需要按网络结构改成内网地址，并用防火墙限制来源。
- 如果本机 Docker CLI 没有 compose 子命令，可用 Docker Desktop 自带的独立 `docker-compose` 命令，配置文件相同。
- 只对外暴露前端 Nginx；FastAPI 只在 Compose 内部网络监听 8000。
- 后端容器健康检查会调用 `/api/healthz`。
- 详细上线步骤与回滚见 [docs/deployment.md](docs/deployment.md)。

## 环境变量

| 变量 | 默认值 | 说明 |
|---|---|---|
| `PARTDB_BASE_URL` | `https://microelec-lab.duckdns.org` | Part-DB 地址（服务端使用） |
| `PARTDB_PUBLIC_URL` | 同 BASE_URL | 页面“打开 Part-DB 原系统”链接 |
| `PARTDB_READONLY_TOKEN` | — | 只读 API Token（服务端密钥，绝不进入前端） |
| `PARTDB_TOKEN_FILE` | — | 可选，从文件读取 Token（如 Docker secret） |
| `SELECTOR_DEMO_MODE` | `false` | 演示数据开关；上线前必须关闭 |
| `SELECTOR_AUTH_MODE` | `basic` | 成员访问控制：`basic` 或 `proxy`（反代已鉴权） |
| `SELECTOR_BASIC_USER` / `SELECTOR_BASIC_PASSWORD` | — | Basic 模式下的访问账号/口令 |
| `SELECTOR_REQUEST_TIMEOUT` | `12` | 单次 Part-DB 请求超时（秒） |
| `SELECTOR_REQUEST_RETRIES` | `2` | 网络/5xx 重试次数 |
| `SELECTOR_UPSTREAM_CONCURRENCY` | `8` | 每批只读请求的并发上限：参数补读、搜索库存回查、库存记录单位核验 |
| `SELECTOR_CACHE_TTL_SECONDS` | `60` | 服务端快照缓存秒数 |
| `SELECTOR_ENABLE_DOCS` | `false` | 是否开放 FastAPI /docs（默认关闭） |
| `SELECTOR_LOG_LEVEL` | `INFO` | 服务端日志级别；不记录令牌/请求头 |
| `SELECTOR_SITE_NAME` | 元器件选型台 | 站点名 |
| `SELECTOR_PORT` | `8080` | Compose 对外端口 |

## 本仓库的后端 API

所有查询站的 `/api/*` 都需要站点 Basic Auth（或由反代提前鉴权）。没有任意代理入口。

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/api/healthz` | 健康检查（无业务数据） |
| GET | `/api/meta` | 站点信息、Part-DB 版本、计数、演示/缓存标志 |
| GET | `/api/categories` | 分类树（含每个节点的器件数） |
| GET | `/api/footprints` | 封装列表 |
| GET | `/api/filters?category_id=` | 该类别下的动态参数筛选条件 |
| POST | `/api/parts/search` | 型号模糊搜索、分类/封装/有库存、参数范围/枚举/文本筛选与分页 |
| GET | `/api/parts/{id}` | 器件详情（参数、数据手册、各位置库存） |

### 搜索请求示例

```json
{
  "q": "LM358",
  "category_id": 2,
  "footprint_id": null,
  "in_stock_only": true,
  "filters": [
    { "name": "增益带宽积", "min": 1, "max": 10 },
    { "name": "通道数量", "values": ["2"] }
  ],
  "page": 1,
  "page_size": 12,
  "sort": "name"
}
```

## 数据适配规则（依据真实 API）

- **分页**：API Platform 的 `page` / `itemsPerPage`；读取 `hydra:member`、`hydra:totalItems`、`hydra:view`，循环取完并缓存 60 秒。
- **完整参数**：类别列表中的 `parameters` 常常只有 id/name；服务端按 `/api/parameters/{id}` 补读 symbol/unit 等字段。
- **库存数量**：以 Part-DB 的 `partLots` 库存记录为唯一优先来源；每份记录保留原始 ID、器件 ID、库位 ID/文字、数量和数量未知状态。同一库位的多份记录不合并。`instock_unknown=true` 显示「免计数取用」；明确 0 仍显示为 0。无批次记录时仅可使用 Part-DB 提供的 `total_instock` 汇总，不使用 `现存数量`/`QTY` 参数覆盖真实库存。缺失或解析失败不会变成 0，也不会变成免计数。
- **位置**：解析器件 `comment` 中行首 `位置：...` 的文本，并合并 Part-DB `partLots` 里的 `storage_location`；详情按每份真实库存记录分别展示；备注位置单独显示，不推定数量或库存记录 ID。
- **数据手册**：读取 `comment` 中带“数据手册 / datasheet”的 Markdown 链接（例如 `数据手册：[TI 数据手册](https://...)`）；`manufacturer_product_url` 作为“厂商页面”另行展示。
- **过滤条件**：不直接透传任意查询参数。服务端构建白名单 DTO，只输出页面需要的字段；不输出原始 comment、附件、订单/供应商、用户、Token 或任意字段。`comment` 仅在内部解析位置与数据手册链接。
- **动态筛选**：选类别后，从该类别（及其子类）的类别参数定义 + 当前器件实际参数值推断：
  - 有数值的 → 数值范围；
  - 指定枚举名（JSON 参数规则里的 `enum_parameter_names`）或值种类较少的文本 → 枚举；
  - 其余 → 文本包含。
  参数规则字典在 `backend/app/data/parameter_rules.json`；`category_parameter_map` 留给后续按现有 Part-DB 分类/参数名建立映射（当前为空，尚未做映射）。

## 安全设计

- 前端不包含 Part-DB Token；只通过同源 `/api/*` 访问后端。
- 上游请求只在 FastAPI 服务端发出，Token 来自环境变量或只读文件；日志不输出 Authorization。
- 本服务**只实现 Part-DB GET**：无更新/删除/导入接口，没有可把任意路径/查询转发给 Part-DB 的通用代理。
- 返回字段采用响应模型白名单；HTTP 错误信息经过裁剪，不转发上游正文。
- 站点默认需要成员访问（Basic Auth 或反代鉴权）；关闭公开索引。
- 超时、401/403、404、5xx 与无效响应都映射为可控错误；上游不可用时使用上次缓存并标记 `stale`。
- Docker 仅暴露前端 Nginx，后端端口不发布到公网。 
- 上线前由管理员确认只读账号权限、反代、HTTPS 与 Token 轮换策略。

> 注：本项目的“只读”是网络与 API 语义，不表示可以公开访问；页面包含库存与物理位置，必须保留成员鉴权。

## 测试

```powershell
# 后端（演示数据，无需网络）
.\.venv\Scripts\python.exe -m pytest backend\tests -q

# 真实 Part-DB 只读连接校验（使用只读或现有自动化 Token 的 GET）
$env:PARTDB_TOKEN_FILE="C:\path\to\readonly_token.txt"
.\.venv\Scripts\python.exe scripts\verify_partdb.py

# 前端类型检查 + 生产构建
cd frontend
npm run build
```

后端测试覆盖：Hydra 分页、401/403 映射、只读请求方法、适配/解析、动态筛选、范围+枚举筛选、库存口径、详情、404、鉴权默认拒绝。

## 截图/素材

- 加载动画：`frontend/public/assets/flower-loader-v2.svg`（用户提供，保留原动画）。
- Logo：`frontend/public/assets/logo-flower.png`，由用户提供的黄色花朵图提取透明底生成。
- 参考：用户提供的立创商城类目页（只参考布局与筛选思路，不包含采购、价格、物流功能）。

## 后续待办

- 等管理员提供独立只读账号与 Token 后，重新跑只读验证并填入部署环境。
- 等 Part-DB 实际导入器件后，回归验证 `part.parameters` 嵌套形状、库存与位置显示。
- 建立 Part-DB 分类/参数名称 → 筛选类型的 JSON 映射（当前保留自动推断；`category_parameter_map` 为空）。
- 若库存规模增大，可在保持 Part-DB 权威性的前提下加入持久化只读快照/索引。
- 用户提供的“搜索/选型”子域与 HTTPS 反代就绪后，按 [docs/deployment.md](docs/deployment.md) 与管理员共同上线。

### 库存页面行为回归

演示数据包含明确 0、正数、免计数与混合库存，LM358 的旧 QTY 参数刻意与真实库存 0 不同。页面测试通过真实本地演示 API 验证搜索卡片、详情及对比中的 DOM 和交互，不连接生产。启动演示后端（`SELECTOR_DEMO_MODE=true`、`SELECTOR_AUTH_MODE=proxy`，仅监听本地）与前端后，在 frontend 运行 `npm run test:pages`；默认 URL 为 `http://127.0.0.1:5173`，可用 `SELECTOR_TEST_URL` 指定。脚本使用已可用的 Playwright/Chromium；复用工具运行时可设置 `PLAYWRIGHT_MODULE_PATH` 为其 playwright 包目录，无需修改项目依赖；浏览器版本与运行时不同时，可用 `SELECTOR_TEST_BROWSER` 指向本机已有 Chromium 可执行文件。
