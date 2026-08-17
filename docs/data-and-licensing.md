# 数据与许可

## Heidelberg 真实案例

首个真实研究区冻结在 `config/m0.yaml`：

| 项目 | 值 |
|---|---|
| bbox | `8.6034,49.3538,8.7414,49.4438` |
| 基准时间 | `2024-01-01T00:00:00Z` |
| 候选时间 | `2025-01-01T00:00:00Z` |
| FullHistory 查询终点 | `2025-01-02T00:00:00Z` |
| 来源 | ohsome `/elementsFullHistory/geometry` |
| 提供方 | Heidelberg Institute for Geoinformation Technology (HeiGIT) |
| 道路过滤 | 机动车道路及 `service=alley` 的线状 OSM way |
| 交换 CRS | `EPSG:4326` |
| 分析 CRS | `EPSG:32632` |

验收冻结运行包含 4,806 条基准道路和 4,979 条候选道路。身份哈希为：

| 产物 | 文件 SHA-256 | 规范内容 SHA-256 |
|---|---|---|
| FullHistory | `7cf862ab02419764711f17b36a4601112c66e3e0bd191c2e8b8a0f2307159f39` | `1d6639e547018eb43a881c521556b2d384c4bbf0b81c267d6b7143e0d31c4223` |
| baseline | `2593e2c7f2c07af2d711e0b581687b2d390b6f75c464826076b8bbc87c263af2` | `1df91f4bf6d3325afee5f239a48d13c67c29f2e3790232d4571f3d1b7ffd7fac` |
| candidate | `7ab09c3eb754c49ac580939ed48287d8090299df90a30adbe16329bd84db2e11` | `26f38afcc5da9d9ec0b835a34d3e5ace95c88d7ba2a61e1d485e6082d45aad0e` |

ohsome 可能改变 feature 顺序，因此 FullHistory 的文件哈希用于完整性，规范内容哈希用于重复获取身份。真实提取保存在 `.roadguard/`，不提交到仓库。

## M8 独立 holdout

M8 严格执行新增三个未用于规则修正的冻结验证集，使用相同的 OSM/ohsome 许可和分发边界：

| 数据集 | bbox | 时间 | 要素数 |
|---|---|---|---:|
| Heidelberg temporal holdout | `8.6034,49.3538,8.7414,49.4438` | 2023-01-01→2024-01-01 | 4,753→4,806 |
| Berlin spatial holdout | `13.3315,52.4750,13.4785,52.5650` | 2024-01-01→2025-01-01 | 15,233→15,732 |
| Seattle spatial holdout | `-122.3986,47.5612,-122.2656,47.6512` | 2024-01-01→2025-01-01 | 8,956→9,114 |

原始文件不进 Git。`reports/m8/real-world-validation.json` 保存 FullHistory、快照、规范化内容和阶段 manifest 的 SHA-256、计数、配置与重建命令；`reports/m8/manifest.json` 再保护这些小型证据文件。

## 离线黄金数据

`tests/fixtures/golden` 是为规则、图分析和 demo 自建的合成道路网络，使用 OSM 风格字段和虚构的 `way/1001` 等标识。它不是 Heidelberg 或其它真实 OSM 提取，不应作为真实道路事实使用。

M7 历史发布在 [reports/m7/demo-manifest.json](../reports/m7/demo-manifest.json) 固定每个 fixture 的字节数、文件 SHA-256、规范内容 SHA-256 和要素数。当前 CI 使用 [M8 黄金基准](../reports/m8/golden-benchmark.json) 按新 engine contract 重新执行七类故障评测。

## 许可与署名

OpenStreetMap 数据依据 Open Data Commons Open Database License 1.0 (ODbL-1.0) 使用。任何包含真实 OSM 数据或基于其生成的地图展示必须显示：

> © OpenStreetMap contributors

并链接到 <https://www.openstreetmap.org/copyright> 或 ohsome 的 <https://ohsome.org/copyrights>。提取或聚合说明应同时注明 HeiGIT ohsome。

RoadGuard 源代码采用 [MIT License](../LICENSE)。合成黄金 fixture 随本仓库以同一项目许可发布。直接软件依赖与容器许可证见 [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md)。

## 分发约束

- 不把未经许可复核的真实 OSM 提取提交到 Git、发布压缩包或演示附件。
- 截图和视频若显示 OSM 栅格，必须保留地图上的贡献者署名。
- JSON/GeoJSON 报告包含真实道路几何时，按 ODbL 数据输出处理。
- 黄金 fixture 可完全离线运行，不需要 OSM 或 ohsome 网络访问。
