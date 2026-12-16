# 部署说明（供与服务器管理员共同确认后执行）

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

- 只读站所有状态都在容器内/内存缓存中；停止并删除本仓库的容器即可回到原状。
- 不改动 Part-DB 数据库，也不修改 Part-DB 配置。反代子域配置由管理员按原流程回退。
