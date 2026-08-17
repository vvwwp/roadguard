# MVP 复现指南

## 完整应用

需要 Docker Engine 24+ 与 Docker Compose v2：

```bash
make mvp-smoke
```

该命令构建并启动 `db -> migrate -> seed -> api -> web`，等待入口就绪，然后验证 `/health` 与 `/api/runs`。打开 <http://localhost:8080>。

如需证明是全新的卷和端口，可使用独立 Compose 项目：

```bash
COMPOSE_PROJECT_NAME=roadguard_m7_clean \
ROADGUARD_WEB_PORT=18080 \
ROADGUARD_DB_PORT=15432 \
make mvp-smoke

COMPOSE_PROJECT_NAME=roadguard_m7_clean \
ROADGUARD_WEB_PORT=18080 \
ROADGUARD_DB_PORT=15432 \
docker compose down --volumes
```

第二条命令只删除名为 `roadguard_m7_clean` 的隔离栈和卷。默认栈可用 `make mvp-down` 停止，数据库卷会保留。

## 开发与 CI 路径

需要 Python 3.11-3.13、uv、Node.js 22、npm 和可用的 PostGIS 16：

```bash
uv sync --frozen --all-extras
npm ci --prefix web
docker compose up -d db
uv run alembic upgrade head
make m7-ci
```

`make m7-ci` 覆盖：

- Ruff lint 与格式检查；
- mypy 严格类型检查；
- 全部单元测试、离线集成测试和 PostGIS 集成测试；
- M7 黄金 fixture 哈希与故障评测重算；
- 冻结 OpenAPI 漂移检查；
- TypeScript 检查和 Vite 生产构建；
- Compose 配置解析。

GitHub Actions 的 `offline-mvp` job 使用 PostGIS service 执行同一目标；`compose-smoke` job 另起完整隔离栈。测试不会请求 ohsome，只有包与容器安装需要网络。

## 固定发布证据

```bash
make m7-verify
```

该命令检查：

1. 黄金 fixture 当前哈希与 `demo-manifest.json` 一致；
2. 七类故障和组合在临时目录中重新生成；
3. M2-M4 全管线重新执行；
4. 确定性场景、门禁、规则和匹配结果逐字段等于冻结基准；
5. 性能快照包含正的耗时与内存观测；
6. 所有发布报告的文件哈希与 `reports/m7/manifest.json` 一致；
7. 当前 FastAPI OpenAPI 等于 `docs/openapi.json`。

重新记录接受时的性能快照：

```bash
make m7-artifacts
git diff -- reports/m7 docs/openapi.json
```

性能受机器影响，不应仅因毫秒级变化更新确定性声明。

## 真实 Heidelberg 全流程

真实获取需要访问 ohsome：

```bash
uv run roadguard acquire \
  --config config/m0.yaml \
  --area heidelberg \
  --out-dir .roadguard/runs/heidelberg-2024-2025

uv run roadguard normalize \
  --run-dir .roadguard/runs/heidelberg-2024-2025

uv run roadguard load \
  --normalized-dir .roadguard/runs/heidelberg-2024-2025/normalized

uv run roadguard versions --area heidelberg
```

从 `versions` 输出取得两个 UUID 后，依次执行：

```bash
uv run roadguard diff \
  --baseline-version-id <baseline-uuid> \
  --candidate-version-id <candidate-uuid> \
  --out-dir .roadguard/m2/heidelberg-release

uv run roadguard validate \
  --baseline-version-id <baseline-uuid> \
  --candidate-version-id <candidate-uuid> \
  --diff-run-id <diff-run-uuid> \
  --out-dir .roadguard/m3/heidelberg-release

uv run roadguard analyze-graph \
  --baseline-version-id <baseline-uuid> \
  --candidate-version-id <candidate-uuid> \
  --diff-run-id <diff-run-uuid> \
  --out-dir .roadguard/m4/heidelberg-release

uv run roadguard gate \
  --validation-run-id <validation-run-uuid> \
  --graph-run-id <graph-run-uuid> \
  --out-dir .roadguard/m4/heidelberg-gate-release
```

输出目录必须是新目录。已验收真实运行的哈希、UUID、计数和性能分别记录在 `docs/m0-acceptance.md` 至 `docs/m6-api-evidence-map.md`。
