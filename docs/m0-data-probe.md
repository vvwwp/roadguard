# M0 数据探查与冻结说明

## 冻结契约

- 首选区域：Heidelberg，bbox `8.6034,49.3538,8.7414,49.4438`。
- 基准：`2024-01-01T00:00:00Z`。
- 候选：`2025-01-01T00:00:00Z`。
- FullHistory 查询终点：`2025-01-02T00:00:00Z`。
- 坐标系：WGS84 (`EPSG:4326`)；返回几何不裁剪。
- 过滤器：机动车道路等级及 `highway=service and service=alley`，并限定 `type:way and geometry:line`。

配置的三个候选 bbox 和完整过滤器见 [`config/m0.yaml`](../config/m0.yaml)。

## 数据源选择

ohsome metadata 在探查时返回 API `1.10.4`，数据时间范围覆盖到 2026-07-27。聚合接口可用，但本环境请求 `/elements/geometry` 返回 HTTP 403。`/elementsFullHistory/geometry` 可用，因此 M0 以 FullHistory 作为唯一真实数据源，并将 403 记录为已知限制。

请求使用 `[2024-01-01, 2025-01-02]`，从而可以在 `2025-01-01` 精确物化候选版本：

```text
validFrom <= snapshot_timestamp < validTo
```

原始响应保留在本地运行目录。ohsome 返回的 feature 顺序不保证稳定，所以运行清单同时记录原始 SHA-256 和按 feature 内容排序后的 `canonical_sha256`；后者才是重复获取的身份哈希。每个物化快照还分别记录文件 SHA-256 和规范内容 SHA-256，用于同时验证产物完整性与语义重复性。

## 初步探查

统一过滤器下的当前探查值如下，最终运行报告会保存完整请求、响应元数据和时间戳：

| 区域 | 道路数 2024→2025 | 长度（米）2024→2025 | 贡献数 |
|---|---:|---:|---:|
| Heidelberg | 4,806 → 4,979 | 540,489.86 → 543,202.65 | 4,479 |
| Berlin | 15,233 → 15,732 | 1,106,332.47 → 1,105,070.40 | 14,548 |
| Seattle | 8,956 → 9,114 | 1,245,379.76 → 1,243,613.51 | 21,750 |

Heidelberg 规模较小且年度变化足够，作为首个真实案例。M0 live 验收要求两版各至少 1,000 条道路，并从 FullHistory 中观察到至少 50 个出现多个有效版本的源要素。

## 许可与署名

历史日期落在 ODbL 1.0 数据范围内。报告和后续地图必须显示：

> © OpenStreetMap contributors

并链接到 [ohsome copyrights](https://ohsome.org/copyrights)。提取和聚合服务由 Heidelberg Institute for Geoinformation Technology（HeiGIT）提供；真实数据不可在未检查许可的情况下复制进仓库。
