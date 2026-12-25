# 部署说明（供与服务器管理员共同确认后执行）

> **更新已运行的 Selector** 请走[维护发布流程：生成发布包 → 上传 VPS → 切换验活 → 更新 GitHub](release-workflow.md)。下面的 Compose 命令只用于首次安装普通只读站或临时环境，不用于已有库存流水的线上实例。

## 1. 先决条件

- 服务器已运行现有 Part-DB（本仓库不修改其服务、数据库、账号权限和反代配置）。
- 管理员在 Part-DB 中创建只读账号，并生成只读 API Token。
- 只读 Token 只授予读取需要的权限组；不要复用管理员账号。
- 准备一个独立子域（例如 `search.example.org` 或 `select.example.org`）与 TLS 证书。
- 只读站自己的成员访问口令（与 Part-DB 账号分开）。

## 2. Docker Compose 启动

```bash
cp .env.example .env
# 编辑 .env：PARTDB_BASE_URL / PARTDB_READONLY_TOKEN / SELECTOR_BASIC_USER / SELECTOR_BASIC_PASSWORD
docker compose up -d --build
docker compose ps
```

- 对外只暴露 `SELECTOR_PORT`（默认 8080）到前端 Nginx。
- 后端只有内部网络中的 8000 端口，不要映射到公网。
- 健康检查：`GET /api/healthz`（后端）或 `GET /healthz`（前端）。

## 3. 反向代理（推荐 Caddy 示例）

```caddy
search.example.org {
    encode zstd gzip
    reverse_proxy 127.0.0.1:8080
    header {
        X-Robots-Tag "noindex, nofollow"
    }
}
```

- 证书由 Caddy 自动签发；也可使用你们现有的 Nginx / 证书体系。
- 如果反代层已经统一做了成员鉴权（如 OAuth2 Proxy / SSO），可把 `SELECTOR_AUTH_MODE=proxy`，并确保后端端口不对公网暴露；否则保持 `basic`。
- 不建议把 Part-DB 与只读站放在同一个可公开访问的目录；使用独立子域。

## 4. 上线检查清单

- [ ] 用只读 Token 执行 `python scripts/verify_partdb.py`，结果为 passed。
- [ ] 用错误口令访问只读站，返回 401；正确口令可正常看到页面。
- [ ] 确认从浏览器网络面板里看不到任何 Part-DB Token。
- [ ] 确认后端端口（8000）只在内网可达。
- [ ] 把 `SELECTOR_DEMO_MODE=false`，确认页面不显示“演示数据”标记。
- [ ] 确认站点首页/接口返回 `X-Robots-Tag: noindex, nofollow`。
- [ ] 与管理员一起检查日志：没有 Authorization、Token、Cookie 内容。
- [ ] 核对 Part-DB 只读账号权限，定期轮换 Token，并更新 `.env` 后重启 backend。

## 5. 回滚

- 首次安装的临时只读站可停止其容器。已有持久库存流水或观察库的实例，按[维护发布流程](release-workflow.md#2-上传并切换-vps-服务)回退镜像与配置，保留数据。
- 不改动 Part-DB 数据库，也不修改 Part-DB 配置。反代子域配置由管理员按原流程回退。


### 库存观察协调（Review 修复）

同站多 worker 必须共享同主机的一份本地持久观察文件（`SELECTOR_STOCK_OBSERVATION_PATH`），并共享操作流水。默认从流水路径派生独立的 `.observations.sqlite3` 文件；未设流水则为项目 `runtime/stock-observations.sqlite3`。仅支持 `SELECTOR_STOCK_OBSERVATION_TOPOLOGY=single_host`。代码使用跨进程 SQLite 事务在源读取前排序、绑定数据库主机及源，并拒绝真实模式内存、相对／UNC路径和与流水共文件；错误不能回退为无协调的写入。不可在线删除该文件重置版本，不能为不同 worker 配不同本地路径。详情及搜索的权威 GET 必须指向同一 Part-DB 源；独立磁盘、多主机、最终一致上游读取副本不在支持范围。见 `stock-movements.md` 的完整限制。

写入默认关闭。实际写入授权、部署组合和验收证据以该环境的发布记录为准；不能仅凭环境变量开启写入。
