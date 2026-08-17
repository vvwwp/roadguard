# RoadGuard API

API 为只读 FastAPI 服务。Compose 默认通过 <http://localhost:8080> 暴露，Swagger UI 位于 `/docs`，冻结契约位于 [openapi.json](openapi.json)。

## 资源

| 方法与路径 | 结果 |
|---|---|
| `GET /health` | 数据库连通性与 Alembic revision |
| `GET /api/areas` | 研究区分页列表 |
| `GET /api/versions` | 版本分页列表，可按 `area_id` 过滤 |
| `GET /api/runs` | 门禁运行分页列表，可按 `area_id`、`status` 过滤 |
| `GET /api/runs/{run_id}` | 运行、版本、差异、验证、图与门禁上下文 |
| `GET /api/runs/{run_id}/changes` | 变化 GeoJSON |
| `GET /api/runs/{run_id}/issues` | validation/graph 问题 GeoJSON |
| `GET /api/runs/{run_id}/metrics` | 网络指标 |
| `GET /api/runs/{run_id}/gate` | 门禁详情、阈值、实际值和触发规则 |
| `GET /api/runs/{run_id}/report` | 核心计数与运行汇总 |

## 分页与筛选

列表使用 `limit` 与 `offset`，`limit` 范围为 1-1000。响应包含：

```json
{
  "items": [],
  "page": {"limit": 100, "offset": 0, "total": 0, "next_offset": null}
}
```

`changes` 与 `issues` 返回 GeoJSON `FeatureCollection`，并带同样的 `page` 对象。

- 通用空间筛选：`bbox=min_lon,min_lat,max_lon,max_lat`
- 变化：重复 `change_type`，值为 `added`、`removed`、`geometry_changed`、`attribute_changed`、`geometry_and_attribute_changed`、`split`、`merge`
- 问题：重复 `stage=validation|graph`、`rule_id`、`severity=error|warning`
- 运行：`status=PASS|WARN|FAIL`

示例：

```bash
curl 'http://localhost:8080/api/runs?status=FAIL&limit=10'

curl 'http://localhost:8080/api/runs/85d70fc4-c2ac-51ab-86dc-8fa48d446856/issues?stage=validation&severity=error'

curl 'http://localhost:8080/api/runs/008ab52a-d9a8-558b-ad83-b61982fcce80/changes?change_type=removed'
```

## 错误结构

```json
{
  "error": {
    "code": "not_found",
    "message": "run not found: ..."
  }
}
```

| HTTP | code | 含义 |
|---:|---|---|
| 404 | `not_found` | 资源不存在 |
| 409 | `evidence_unavailable` | 运行存在，但没有版本一致的差异证据关系 |
| 422 | `validation_error` / `invalid_bbox` | UUID、枚举、分页或 bbox 非法 |
| 503 | `storage_unavailable` | 数据库不可用或未迁移 |
| 500 | `roadguard_error` | 其它领域错误 |

## 一致性约束

- 列表有稳定排序；分页不会依赖数据库自增 ID 的偶然顺序。
- `/report` 的变化与问题计数和对应 GeoJSON 查询的 `page.total` 一致。
- `roadguard report` 复用同一查询契约，并额外导出 CSV 与 Markdown。
- `/changes` 不会在缺失关联时猜测其它 `diff_run`。
- CORS 默认只允许本地 Vite 地址；Compose 额外允许默认 Web 地址。所有公开业务路由只有 `GET`。
