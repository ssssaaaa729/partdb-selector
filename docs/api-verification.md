# Part-DB API 只读验证记录

日期：2026-12-16（Asia/Shanghai）
站点：https://microelec-lab.duckdns.org
Part-DB：2.21.2
OpenAPI：`docs/partdb-openapi-2.21.2.json`（从 `/api/docs.json` 实时拉取，`Accept: application/vnd.openapi+json`，59 条路径 / 265 个 schema）

> 本次校验用项目中已有的自动化令牌只做了 GET 请求，没有写入 Part-DB。
> 正式部署将改用管理员提供的独立只读账号与只读 API Token，并重新跑一遍权限校验。

## 已确认的接口与真实响应

| 接口 | 结果 |
|---|---|
| `GET /api/info` | 200；`version=2.21.2`，返回 title / locale / timezone / banner 等 |
| `GET /api/tokens/current` | 200；确认当前令牌可读取信息（令牌不会写入代码或日志） |
| `GET /api/categories?itemsPerPage=1` | 200；`hydra:totalItems=36` |
| `GET /api/footprints?itemsPerPage=1` | 200；`hydra:totalItems=50` |
| `GET /api/parts?itemsPerPage=1` | 200；`hydra:totalItems=0` |
| `GET /api/storage_locations?itemsPerPage=1` | 200；`hydra:totalItems=0` |
| `GET /api/parameters/1` | 200；示例字段：`element, formatted, group, id, name, symbol, unit, value_text` |

## 分页机制（已实测）

- API Platform 分页参数：`page` 与 `itemsPerPage`。
- 集合响应读取：`hydra:member`（数组）与 `hydra:totalItems`（总数）。
- `hydra:view` 中提供 `hydra:first` / `hydra:last` / `hydra:previous` / `hydra:next`。
- 实测 `/api/categories?itemsPerPage=2&page=1..3` 分别返回 id 1–2、3–4、5–6；`totalItems` 始终为 36，`hydra:last` 为 page=18。
- 适配层使用 `hydra:member` + `hydra:totalItems` 循环取完所有页，并在没有总数时按短页判断结束。

## 字段核对（OpenAPI + 真实响应）

### Category / Footprint
- Category：`id, name, parent, full_path, parameters, comment, ...`
- Footprint：`id, name, parent, full_path, comment, ...`
- 类别与封装的分页总数与 Part-DB 当前数据一致（36 / 50）。

### Part（OpenAPI `Part-Read` 字段）
名称、描述、备注、分类、封装、厂商、型号、参数、库位批次等字段名：
`name, description, comment, category, footprint, manufacturer, manufacturer_product_number, manufacturer_product_url, parameters, partLots, total_instock, lastModified` 等。
注意：
- “备注”在 API 中是 `comment`；“厂商型号”是 `manufacturer_product_number`。
- 分类、封装、厂商等关联是嵌套对象，可用对象里的 `id/name/full_path`；IRI（如 `/api/categories/2`）也能解析出 ID。
- 库存总量字段是 `total_instock`；每个库位批次在 `partLots` 中，字段包含 `amount, storage_location, instock_unknown`。

### Parameter（实际 `/api/parameters/1` 响应）
`{ "@id", "@type", "symbol", "unit", "value_text", "group", "element", "name", "id", "formatted" }`。
- `element` 指向拥有该参数的类别或器件（例如 `/api/categories/2`）。
- 类别列表中的 `parameters` 往往只有 `@id/@type/name/id`，缺少 symbol/unit；适配层会按 id 再读 `/api/parameters/{id}` 获取完整定义。
- 器件参数的嵌套形状尚未在真实器件上验证：当前实例中 parts 为 0。适配层兼容“嵌套对象已包含 value_* 字段”和“只有 id/name 引用需要补读”两种形态，并在过滤/展示前统一为同一 DTO。

## 待朋友提供的环境

1. 一个独立只读账号（不要复用管理员）。
2. 该账号的只读 API Token，至少能 GET：parts、categories、footprints、parameters、part_lots（若通过器件嵌套读取）、storage_locations、manufacturers（若需要厂商名）。
3. 反代子域（search / select）与 HTTPS 证书。
4. 将 Part-DB 的 `PARTDB_BASE_URL`、只读令牌填入服务端 `.env`（不写入前端、不提交 Git）。

## 实际响应样例

保存在 `docs/samples/`：
- `info.json`
- `parameter-1.json`
- `categories-page1.json`
- `footprints-page1.json`
- `parts-empty.json`
- `part_lots-empty.json`
- `storage_locations-empty.json`

`docs/partdb-openapi-2.21.2.json` 可直接导入 ApiPost 查看接口定义。
