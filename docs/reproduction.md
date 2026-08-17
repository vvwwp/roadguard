# MVP 复现指南

## 完整应用

需要 Docker Engine 24+ 与 Docker Compose v2：

```bash
make mvp-smoke
```

该命令构建并启动 `db -> migrate -> seed -> api -> web`，等待入口就绪，然后验证 `/health` 与 `/api/runs`。打开 <http://localhost:8080>。

如需证明是全新的卷和端口，可使用独立 Compose 项目：

```bash
COMPOSE_PROJECT_NAME=roadguard_m8_clean \
ROADGUARD_WEB_PORT=18080 \
ROADGUARD_DB_PORT=15432 \
make mvp-smoke

COMPOSE_PROJECT_NAME=roadguard_m8_clean \
ROADGUARD_WEB_PORT=18080 \
ROADGUARD_DB_PORT=15432 \
docker compose down --volumes
```

第二条命令只删除名为 `roadguard_m8_clean` 的隔离栈和卷。默认栈可用 `make mvp-down` 停止，数据库卷会保留。

## 开发与 CI 路径

需要 Python 3.11-3.13、uv、Node.js 22、npm 和可用的 PostGIS 16：

```bash
uv sync --frozen --all-extras
npm ci --prefix web
uv run roadguard --version
docker compose up -d db
uv run alembic upgrade head
make m8-ci
```

`make m8-ci` 覆盖：

- Ruff lint 与格式检查；
- mypy 严格类型检查；
- 全部单元测试、离线集成测试和 PostGIS 集成测试；
- M8 黄金 fixture、99 条 calibration 复核和三个 holdout 证据校验；
- 冻结 OpenAPI 漂移检查；
- TypeScript 检查和 Vite 生产构建；
- Compose 配置解析。

GitHub Actions 的 `offline-mvp` job 使用 PostGIS service 执行同一目标；`compose-smoke` job 另起完整隔离栈并运行 Chromium 桌面/移动冒烟。测试不会请求 ohsome，只有包、浏览器与容器安装需要网络。

## 固定发布证据

```bash
make m8-verify
```

该命令检查：

1. 原 Heidelberg 99 条问题身份唯一且全部有复核结论；
2. 三个 holdout 的 134 条问题与首跑/最终 gate 历史完整；
3. Berlin 四条处置与原始错误计数一致；
4. 声明有界的 overlap/ratio 字段都位于 `[0,1]`；
5. 七类合成故障和组合在临时目录中重建并等于 M8 冻结基准；
6. 所有 M8 报告哈希与 `reports/m8/manifest.json` 一致；
7. 当前 FastAPI OpenAPI 等于 `docs/openapi.json`。

`make m7-verify` 仍可校验 `v0.1.0` 历史制品哈希；当 M8 engine/settings contract 已生效时，它会明确报告历史基准已 superseded，不把合法的规则升级误报为回归。当前开发和 CI 验收使用 `make m8-verify`。M8 final pipeline 必须记录 `project_version=0.2.0rc1` 且 `git_dirty=false`，否则验证器失败。

重新记录接受时的性能快照：

```bash
make m8-artifacts
git diff -- reports/m8 docs/openapi.json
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

从 `versions` 输出取得两个 UUID 后，可以一次执行：

```bash
uv run roadguard run \
  --baseline-version-id <baseline-uuid> \
  --candidate-version-id <candidate-uuid> \
  --out-dir .roadguard/pipeline/heidelberg-release

uv run roadguard report \
  --run-id <gate-result-uuid> \
  --out-dir .roadguard/reports/heidelberg-release
```

`run` 与以下逐阶段命令产生相同的阶段 UUID 和核心结果；`FAIL` 返回 1，`PASS/WARN` 返回 0。需要单独重跑时依次执行：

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
