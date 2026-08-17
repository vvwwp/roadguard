# M6 API 与证据地图验收

## 范围与决策

M6 以 PostGIS 为唯一权威数据源，使用 `gate_result.id` 作为公开 `run_id`，没有增加统一运行表或数据库迁移。Alembic head 保持 `0004_m4`。API 与 Web 只读；长时间差异、验证、图分析和门禁计算仍由 CLI 执行。

## 本地启动

```bash
make m6-up
make m6-smoke
```

Web 与反向代理 API 位于 <http://localhost:8080>，OpenAPI 文档位于 <http://localhost:8080/docs>。Compose 依赖链为 `db -> migrate -> seed -> api -> web`，迁移和 seed 是一次性容器。`ROADGUARD_WEB_PORT` 可覆盖默认 Web 端口。

固定 seed 使用仓库黄金样例并可重复执行：

| 场景 | run_id | 结论 |
| --- | --- | --- |
| 正常候选 | `187c78bf-4f4f-58af-8781-d0124c42f2e4` | PASS |
| 静态规则故障 | `db08dc68-9bd7-5823-9638-591af7a6ea9e` | FAIL |
| 网络故障 | `d948d88c-d7ed-5b8f-9ba2-1c930d272f47` | FAIL |

## API 契约

已实现：

- `GET /health`
- `GET /api/areas`
- `GET /api/versions`
- `GET /api/runs`
- `GET /api/runs/{run_id}`
- `GET /api/runs/{run_id}/changes`
- `GET /api/runs/{run_id}/issues`
- `GET /api/runs/{run_id}/metrics`
- `GET /api/runs/{run_id}/gate`
- `GET /api/runs/{run_id}/report`

列表使用稳定排序和 `limit`/`offset` 分页。`changes` 与 `issues` 返回带 `page` 元数据的 GeoJSON `FeatureCollection`；筛选支持 `bbox=min_lon,min_lat,max_lon,max_lat`、重复的 `change_type`、`stage`、`rule_id` 和 `severity` 参数。非法枚举、UUID、bbox 或分页返回统一 422 错误结构。

运行上下文按 `gate_result -> validation_run/graph_run -> diff_run -> dataset_version` 串联。只有验证与图阶段的 `diff_run_id` 一致且版本对匹配时才返回变化证据；缺少一致关联时 `/changes` 返回 `409 evidence_unavailable`，不会猜测其它 diff。`/report` 的变化和问题计数与对应查询接口一致。

## Web 验收

Vite + TypeScript + MapLibre 客户端提供中文运行选择、PASS/WARN/FAIL、版本摘要、变化、问题和网络影响视图。变化按类型着色；问题支持阶段、规则 API 参数与严重度；网络影响固定查询 graph 阶段证据。运行、视图、门禁和证据筛选写入 URL，可重载恢复。

MapLibre 使用 OSM 栅格并显示 `OpenStreetMap contributors` 署名。地图先绘制中性背景，外部瓦片失败不影响 PostGIS GeoJSON 证据。Playwright 在 1440x960 与 390x844 视口验证了加载、筛选、详情、URL 恢复和空网络证据；移动端没有横向溢出，地图 canvas 为 343x390，重载后的控制台错误数为 0。

## 目标规模

本地 Heidelberg 真实冻结版本为 4,806 到 4,979 个道路要素，关联 diff 含 1,898 条非 `unchanged` 变化。M3 产生 99 条问题，M4 分析 300 个固定 OD 对并产生 13 项指标。通过本地 Uvicorn/PostGIS 热请求各测三次：

| 请求 | 结果规模 | 响应时间 |
| --- | ---: | ---: |
| 运行详情 | 4,979 个候选要素 | 3.4-4.3 ms |
| 变化第一页 | 1,000 条 / 798 kB | 24.8-30.6 ms |
| 变化第二页 | 898 条 / 759 kB | 23.8-51.4 ms |
| 问题 | 99 条 / 69 kB | 7.7-10.6 ms |
| 汇总报告 | 1,898 变化、99 问题、13 指标 | 7.8-8.6 ms |

首次运行详情冷请求为 35.7 ms。两页变化总载荷约 1.56 MB，当前规模不满足引入矢量瓦片的必要条件。

## 验收命令

```bash
uv run ruff check src tests scripts
uv run ruff format --check src tests scripts
uv run mypy src/roadguard
TMPDIR=/tmp uv run pytest -q
TMPDIR=/tmp ROADGUARD_DB_TEST=1 uv run pytest \
  tests/integration/test_m6_api.py \
  tests/integration/test_m1_postgis.py \
  tests/integration/test_m2_postgis.py \
  tests/integration/test_m3_postgis.py \
  tests/integration/test_m4_postgis.py -q
npm ci --prefix web
npm run build --prefix web
docker compose config -q
make m6-smoke
```

真实 Heidelberg 制品、Playwright 截图、数据库卷、`node_modules` 和构建产物保持未跟踪。

## 已知限制与下一入口

- OSM 栅格依赖外部网络，但证据图层和中性背景离线可用。
- GeoJSON 客户端会分页拉取全部匹配证据；只有实测规模显著增加后才评估 MVT。
- M6 不提供 `POST /runs`、在线编辑、审批或用户权限。
- Vite 报告 MapLibre 主 bundle 约 1.07 MB（gzip 约 291 kB）；不阻塞当前单页本地查看器，M7 可按发布预算决定是否拆包。

下一入口为 M7：发布文档、CI、固定展示材料、发布说明和版本标签。
