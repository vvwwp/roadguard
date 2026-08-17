# M4 网络影响与门禁

M4 从两个已导入的 `road_feature` 版本直接构建 NetworkX 有向多重图，对固定起终点执行距离最短路比较，并将 `RG301` 至 `RG304`、指标和最终门禁结论持久化。主管线不使用 OSMnx 简化，因此每条图边都保留稳定 `edge_id` 与 `source_id`，问题记录可以回到原始道路要素。

## 图与抽样契约

- 道路几何先转换到研究区 `analysis_crs`，在线交点处分段，再以 0.5 m 容差吸附端点。
- `forward` / `reverse` 按规范化方向生成单向边；`both` 与 `unknown` 生成双向边。
- 小于 1 m 的分段不进入图。每条边记录 `source_id`、分段序号、方向、米制长度和几何。
- 使用种子 `20260817` 对基准图中可达的有序 OD 对稳定排序，最多选 300 对。
- OD 坐标由基准图冻结，在候选图中 1 m 内映射。无法映射的样本保留排除原因、计入原始 300 对分母，并由 `RG304` 检查映射损失比例。
- 当前权重是距离；旅行时间仍是后续可选权重，不参与本版门禁。

全部参数冻结在 `config/m0.yaml` 的 `graph` 节，并进入 `settings_sha256`。相同版本和配置生成相同运行 UUID、样本、问题 UUID 与字节一致的导出制品。

## 网络规则

| 规则 | 严重度 | 初始阈值与证据 |
|---|---|---|
| `RG301_REACHABILITY_LOSS` | error | 基准可达且候选映射成功的 OD 对在候选中不可达；记录基准路径与 source ID |
| `RG302_ROUTE_STRETCH` | warning | 候选距离比基准增加超过 25%；记录前后距离、比例和两条路径的 source ID |
| `RG303_SMALL_EDIT_LARGE_IMPACT` | error | 单个网络相关编辑不超过要素数的 15%，且影响至少 2% 已映射样本；记录具体 source ID 与样本 ID |
| `RG304_SAMPLE_MAPPING_LOSS` | warning | 无法映射的冻结 OD 对超过全部请求样本的 5%；记录损失比例、数量和样本 ID |

`RG303` 只把增删、几何或单行方向变化视为当前距离图的潜在原因。名称、道路等级等不会改变当前图权重的属性变化不参与路径归因。归因含义是“该编辑位于受影响的基准最短路径”，用于生成可复核候选，并不宣称反事实因果证明。

## 持久化与制品

迁移 `0004_m4` 增加：

- `graph_run`：输入版本、可选 diff 运行、完整配置与哈希、摘要和问题数。
- `graph_issue`：`RG301` 至 `RG304` 的阈值、实际值、source ID、样本和 WGS84 几何证据。
- `metric_result`：节点、边、样本、不可达、绕行和编辑计数/比例。
- `gate_result`：关联的 M3 验证运行、M4 图运行、聚合策略、触发规则和最终状态。

迁移 `0005_m8` 将 `RG304_SAMPLE_MAPPING_LOSS` 加入持久化规则约束。

`roadguard analyze-graph` 导出 `summary.json`、`metrics.json`、`samples.json`、`issues.json`、`issues.geojson` 和带哈希的 `manifest.json`。`roadguard gate` 导出 `gate.json` 与 manifest；门禁为 `FAIL` 时 CLI 返回退出码 1，可直接阻断 CI。所有 manifest 还记录项目版本、Git commit、dirty 状态和源码内容派生的 build identity。

```bash
uv run alembic upgrade head
uv run roadguard analyze-graph \
  --baseline-version-id <baseline-uuid> \
  --candidate-version-id <candidate-uuid> \
  --out-dir .roadguard/m4/graph-v1

uv run roadguard gate \
  --validation-run-id <validation-run-uuid> \
  --graph-run-id <graph-run-uuid> \
  --out-dir .roadguard/m4/gate-v1
```

需要接受已逐项复核的问题时，传入 `--dispositions <json>`。文档必须绑定版本对、stage、issue UUID、规则、排序后的 source IDs、动作、理由和身份哈希；原始 `validation_issue` / `graph_issue` 不会修改或删除。gate summary 同时报告原始与处置后计数。

## 门禁聚合

默认策略为：M3 或 M4 的 `error` 触发 `FAIL`，只有 `warning` 时为 `WARN`，没有触发项时为 `PASS`。策略位于 `config/m0.yaml` 的 `gate` 节并具有独立哈希。门禁只聚合数据库中已完成的 M3/M4 结果，不重新执行规则；两个运行必须引用同一对数据版本。

## 黄金验收

`candidate-network-fault.geojson` 只从基准删除 `way/1005`，静态 M3 验证保持 `PASS`。M4 对基准的 56 个可达有序 OD 对全部成功映射，其中 5 个超过 25% 绕行阈值，最大绕行约 41.42%。结果稳定生成 5 条 `RG302` 和 1 条 `RG303`；`RG303` 回溯到 `way/1005`，最终门禁为 `FAIL`。

`tests/unit/test_graph_engine.py` 验证交点分段、双向边、source-to-edge 映射、固定抽样和重复性。`tests/integration/test_m4_postgis.py` 在新建 PostGIS 数据库中执行全部迁移、规范化、导入、M3 验证、M4 图分析、门禁与二次运行字节比较。

```bash
make m4-integration
```

## 已知限制

- 规范化数据没有保留 OSM node ID，交点通过投影几何推导；未正确标注层级、桥隧的立交可能需要人工复核。
- `unknown` 单行方向按双向处理，避免仅凭缺失属性制造不可达；`RG102` 负责单独提示属性风险。
- 固定 OD 是确定性抽样而非完整全对全分析；小区域节点不足时会使用所有基准可达有序对。
- `RG303` 是透明的路径归因候选，不替代逐编辑的反事实重算。
