# M1 版本化导入

M1 将一个不可变的 M0 acquisition run 转换为可校验的 GeoParquet，再以同一份
normalization manifest 导入 PostGIS。输入目录不被修改，输出目录存在时命令失败。

## 快速路径

```bash
docker compose up -d db
uv run alembic upgrade head
uv run roadguard normalize \
  --run-dir .roadguard/runs/heidelberg-2024-2025-m0-final2
uv run roadguard load \
  --normalized-dir .roadguard/runs/heidelberg-2024-2025-m0-final2/normalized
uv run roadguard versions --area heidelberg
```

数据库连接优先使用 `ROADGUARD_DATABASE_URL`；未设置时使用
`ROADGUARD_DB_NAME`、`ROADGUARD_DB_USER`、`ROADGUARD_DB_PASSWORD`、
`ROADGUARD_DB_HOST` 和 `ROADGUARD_DB_PORT`。

## 规范化契约

规范化 manifest schema 为 `m1-normalization/v1`。每个版本输出一个 GeoParquet，
保留 WGS84 LineString 的 WKB 和 GeoParquet `geo` 元数据。行按 `source_id` 排序，
内容哈希只依赖排序后的规范字段，不依赖上游 feature 顺序或 manifest 生成时间。

固定字段包括：

- `normalized_id`：`osm:<@osmId>`。
- `source_id`、`source_version`、`valid_from`、`valid_to`。
- `road_class`、`name`、`oneway_direction`、`maxspeed_raw`。
- 完整非元数据 OSM tags、`geometry` 和投影到区域分析 CRS 的 `length_m`。

`oneway` 映射为 `forward`、`reverse`、`both` 或 `unknown`。未知道路等级和属性值
保留给后续质量规则，不在 M1 静默丢弃。

## 数据库契约

Alembic revision `0001_m1` 创建 `study_area`、`dataset_version` 和 `road_feature`。
版本 UUID 由固定 namespace、区域、快照时间、规范化契约哈希和内容哈希确定性生成。
`road_feature` 使用 `(dataset_version_id, normalized_id)` 复合主键，并有 source/class
索引和 geometry GiST 索引。

`roadguard load` 在单一事务中导入 baseline/candidate。相同内容的重复导入为 no-op；
同一确定性版本 ID 但元数据、行数或指标不一致时回滚并报告可重复性错误。

## M1 验收

```bash
make m1-integration
make m1-real
```

黄金样例在两个全新临时数据库中得到相同版本 UUID、17 条道路、指标和空间查询结果；
重复导入不增加行数。Heidelberg final 输入得到：

| 版本 | 要素数 | 总长度（米） |
|---|---:|---:|
| 2024-01-01 | 4,806 | 554,237.0375214219 |
| 2025-01-01 | 4,979 | 556,738.3985593831 |

真实输入仍只保存在 `.roadguard/`，因此 M1 默认 CI 测试不依赖外部网络。
