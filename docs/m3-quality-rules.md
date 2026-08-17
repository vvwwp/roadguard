# M3 质量规则

M3 对两个已经导入的版本执行 `RG001` 至 `RG203`。候选版本是静态检查的主体；基准版本只用于长度、单行、属性完整度和连通性回归比较。每次运行都以输入版本 UUID 和冻结规则配置哈希生成确定性 `validation_run`，并把每个结果存为 `validation_issue`。

## 规则契约

| 规则 | 初始严重度 | 检查内容 |
|---|---|---|
| `RG001_REQUIRED_ID` | error | source ID 为空或在候选版本内重复 |
| `RG002_GEOMETRY_VALID` | error | 几何为空、无效或非 LineString |
| `RG003_COORDINATE_BOUNDS` | error | 完整 way 与研究区缓冲完全不相交；合法跨界 way 不报错 |
| `RG004_LENGTH_OUTLIER` | warning | 零长度、极短或相对基准长度异常突变 |
| `RG101_ROAD_CLASS_VALID` | error | 道路等级不在配置白名单 |
| `RG102_ONEWAY_TRANSITION` | error / warning | 非法单行枚举为 error；合法但高风险的方向变化为 warning |
| `RG103_ATTRIBUTE_REGRESSION` | warning | 与同 source ID 的基准相比关键属性变得缺失 |
| `RG201_DUPLICATE_SEGMENT` | error | 两条候选道路双向覆盖率均超过阈值且 layer/bridge/tunnel 兼容 |
| `RG202_NEAR_MISS_ENDPOINT` | warning | 很近的端点未连接且没有几何交点 |
| `RG203_COMPONENT_REGRESSION` | error | 连通分量增加或最大分量占比显著下降 |

阈值位于 `config/m0.yaml`：最短长度 1 m、长度异常比例 5、研究区缓冲 25 m、端点容差 1 m、重复覆盖率 95%、关键属性完整度下降 10 个百分点、最大连通分量占比下降 5 个百分点。距离都在研究区的分析投影坐标系中计算。

M8 的 `RG201` 覆盖率为 `min(first covered / first length, second covered / second length)`，每个覆盖率与最终值都限制在 `[0,1]`。buffer 使用 flat 端帽，避免短连接段因圆形端帽面积膨胀而超过 1；显式不同的 `layer`、`bridge` 或 `tunnel` 不作为重复段比较。缺失层级标签仍可能需要人工复核。

## 结构化证据

每个 `validation_issue` 保存稳定问题 UUID、`rule_id`、严重度、关联 source ID、说明、实际值、期望值、额外证据和可选 WGS84 证据几何。`roadguard validate` 另导出：

- `summary.json`：按规则和严重度的确定性计数。
- `issues.json`：完整结构化问题记录及 WKB 证据。
- `issues.geojson`：可直接在 QGIS 复核的证据几何。
- `manifest.json`：输入版本、分析 CRS、配置哈希、状态和制品哈希。

运行命令如下。输出目录必须是新目录，避免覆盖历史证据。

```bash
docker compose up -d db
uv run alembic upgrade head
uv run roadguard validate \
  --baseline-version-id <baseline-uuid> \
  --candidate-version-id <candidate-uuid> \
  --out-dir .roadguard/m3/validation-v1
```

当前 `PASS`、`WARN`、`FAIL` 是 M3 问题严重度的汇总状态，不是 M4 的发布门禁结论。

## 黄金验收

`tests/unit/test_validation_rules.py` 为每条规则维护阳性、阴性或边界样例，并验证问题 ID 的重复运行稳定性。`tests/integration/test_m3_postgis.py` 在新建 PostGIS 数据库中执行迁移、规范化、导入、验证、问题持久化和二次运行字节级制品比较。

```bash
make m3-integration
```

结果：

| 输入 | M3 状态 | 问题 |
|---|---|---|
| `candidate-normal.geojson` | `PASS` | 0 |
| `candidate-fault.geojson` | `FAIL` | `RG101_ROAD_CLASS_VALID`（`way/1007`）、`RG201_DUPLICATE_SEGMENT`（`way/1002` / `way/1011`） |

故障样例中的删除关键连接边和路径影响属于 M4 的图分析与门禁范围。M3 不会把网络行为退化伪造成静态几何或属性问题；M4 应用固定起终点与要素到图边映射对这些故障验收。

## 限制与下一入口

- M0/M1 会在导入前拒绝重复 ID 和非法线几何；`RG001` / `RG002` 仍独立保留，以便后续来源或直接候选输入可得到一致问题记录。
- `RG201` 和 `RG202` 是确定性候选异常。相邻并行道路、缺失层级标签和基线既存缺陷仍需要人工复核。
- `RG203` 使用端点吸附后的无向连通性；方向可达性、最短路径绕行和小编辑大影响严格留给 M4。

道路图、固定起终点抽样、`RG301` 至 `RG304`、门禁聚合和关键连接边黄金验收见 `docs/m4-network-gate.md`。
