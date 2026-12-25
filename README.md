# PartDB Selector · 元器件查询与选型平台

面向实验室成员的选型台：查器件、比参数、看库位，并在授权环境中领用或归还库存。**Part-DB 是唯一权威库存来源**，Selector 的缓存只用于加快查询，不是另一套库存账本。

## 当前版本：v0.1.0

| 功能 | 说明 |
| --- | --- |
| 器件查询与选型 | 按型号、类别、封装、参数和库存筛选，支持库存排序与多器件对比。 |
| 缓存优先搜索 | 搜索或排序先显示当前条件下的缓存结果，库存回查完成后自动更新数量与排序。不必等逐件回查才显示列表；首次启动没有目录快照时仍需加载。 |
| 器件详情 | 查看规格书、库位和各条库存记录。明确的零库存与「免计数取用」分开显示。 |
| 领用与归还 | 在已配置并授权的环境中，按库存记录提交操作，并查看操作历史与待确认状态。**新部署默认关闭写入。** |

技术栈：Vue 3、TypeScript、Element Plus、FastAPI、HTTPX、Docker Compose。

## 本地演示

建议使用 Python 3.12 和 Node.js 22。演示只使用虚构器件，不连接真实库存，也不能提交真实领用或归还。

**后端**（在仓库根目录，PowerShell）：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

在 `.env` 中设置演示参数，其它参数可保留示例值：

```dotenv
SELECTOR_DEMO_MODE=true
SELECTOR_AUTH_MODE=basic
SELECTOR_BASIC_USER=lab-member
SELECTOR_BASIC_PASSWORD=change-this
SELECTOR_STOCK_WRITE_ENABLED=false
```

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload --port 8000
```

**前端**（另开一个终端）：

```powershell
cd frontend
npm ci
npm run dev -- --host 127.0.0.1
```

打开 [http://127.0.0.1:5173](http://127.0.0.1:5173)，使用 `.env` 中设置的演示账号和口令。前端把 `/api` 转发给本地后端。若没有出现登录提示，可先打开 [同站的 `/api/meta`](http://127.0.0.1:5173/api/meta) 登录，再返回首页。

### 演示截图

截图仅用于展示页面布局，不代表当前真实库存或已授权的写入功能。

| 首页 | 器件查询 | 器件详情 |
| --- | --- | --- |
| ![首页](docs/screenshots/home.png) | ![器件查询](docs/screenshots/search-category.png) | ![器件详情](docs/screenshots/detail.png) |

## 部署与更新

| 场景 | 说明 |
| --- | --- |
| 首次安装只读实例 | 按[部署说明](docs/deployment.md)配置自己的 `PARTDB_BASE_URL`、成员鉴权，以及独立只读 API Token。前端通过反代访问，后端端口不直接暴露到公网。 |
| 更新已运行的 VPS 实例 | 按[标准发布流程](docs/release-workflow.md)生成并上传 `.pyz` 发布包，预检、备份、切换和验活。不要用首次安装的 Compose 命令覆盖线上实例。 |
| 库存写入 | 由服务端显式接入获授权的写入适配器，并保留操作流水和库存观察。仅设置 `SELECTOR_STOCK_WRITE_ENABLED=true` 不会开启写入。见[库存操作说明](docs/stock-movements.md)。 |

常用配置见 [`.env.example`](.env.example)。`PARTDB_READONLY_TOKEN` 或 `PARTDB_TOKEN_FILE` 仅在服务端使用，不进入前端。`SELECTOR_AUTH_MODE=proxy` 仅用于可信反代已完成成员鉴权的部署；业务 API 不能绕过反代公开访问。

## 常用 API

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/api/healthz` | 进程健康；不包含业务数据。 |
| GET | `/api/meta` | 目录状态、缓存标志与计数。 |
| GET | `/api/categories`、`/api/footprints`、`/api/filters?category_id=2` | 分类、封装和动态参数筛选条件。 |
| POST | `/api/parts/search?stock=preview` | 按当前条件用缓存筛选、排序和分页，不等待逐件回查库存。 |
| POST | `/api/parts/search?stock=refresh` | 后台回查后的搜索结果；不提交库存变动。省略 `stock` 时保留原同步搜索行为。 |
| GET | `/api/parts/{id}`、`/api/parts/{id}/stock` | 器件详情与各条库存记录。 |
| GET | `/api/stock-history` | 查询本站记录的库存变动历史。 |

搜索请求示例：

```json
{
  "q": "LM358",
  "category_id": 2,
  "in_stock_only": true,
  "filters": [{ "name": "增益带宽积", "min": 1, "max": 10 }],
  "page": 1,
  "page_size": 12,
  "sort": "stock_desc"
}
```

库存数量以 Part-DB 库存记录为准，不由器件的自定义 `QTY` 等参数覆盖。无法确认的数量不会当作零；缓存过期或读取失败时会标记状态。详情、参数适配和测试边界见[库存操作说明](docs/stock-movements.md)、[验收说明](docs/stock-acceptance.md)与 [API 验证记录](docs/api-verification.md)。

## 开发与验证

- `backend/`：Part-DB 客户端、搜索、库存读取与受保护的库存操作。
- `frontend/`：查询、筛选、详情、对比和库存操作页面。
- `docs/`、`scripts/`：部署说明、回归验收和只读验证工具。

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests scripts/tests -q
npm --prefix frontend run build
```

浏览器完整回归见[库存验收说明](docs/stock-acceptance.md)。本地演示或只读验活不能替代真实写入验收；不在生产库存上做试扣。
