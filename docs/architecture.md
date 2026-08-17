# RoadGuard 架构

## 目标与边界

RoadGuard 把道路版本发布判断拆为可重复的批处理阶段。核心计算不依赖 Web；数据库中的每个结果都保留输入版本、规则配置、哈希和证据关系，评审者可以从最终门禁回到问题、变化和源要素。

```mermaid
flowchart TB
    subgraph Inputs["Inputs"]
        O["ohsome FullHistory"]
        F["Frozen offline fixtures"]
    end
    subgraph Batch["Deterministic CLI pipeline"]
        A["Acquire + materialize"]
        N["Normalize"]
        L["Load"]
        D["Diff M2"]
        V["Validation M3"]
        G["Graph impact M4"]
        Q["Gate"]
        R["JSON / CSV / Markdown report"]
        B["Fault benchmark M5"]
    end
    P[("PostgreSQL 16 + PostGIS")]
    API["FastAPI read-only query layer"]
    WEB["Nginx + MapLibre evidence viewer"]

    O --> A
    F --> A
    A --> N --> L --> P
    P --> D --> P
    P --> V --> P
    P --> G --> P
    V --> Q
    G --> Q
    Q --> P
    P --> R
    F --> B
    P --> API --> WEB
```

## 组件职责

| 组件 | 职责 | 不负责 |
|---|---|---|
| `acquisition` / `pipeline` | ohsome 请求、重试、原始响应与快照哈希 | 数据质量判断 |
| `normalization` | 道路过滤、字段规范化、投影长度、GeoParquet | 静默修复非法输入 |
| `storage` | SQLAlchemy 模型、Alembic、事务导入与查询 | 业务规则聚合 |
| `diff` | 稳定 ID、几何覆盖匹配、拆分/合并与变化证据 | 把所有变化当作质量问题 |
| `validation` | `RG001-RG203` 静态、属性和拓扑规则 | 路径影响 |
| `graph` | 有向图、固定 OD、可达性、绕行和 `RG301-RG304` | 完整导航产品 |
| `gate` | 聚合结构化 finding 与逐问题 disposition 为 `PASS/WARN/FAIL` | 重新执行规则或删除原始问题 |
| `reporting` | 故障评测、CSV/JSON/Markdown 和性能快照 | 声称真实总体 precision/recall |
| `api` | 只读分页查询和 GeoJSON | 发起长时间计算或修改结果 |
| `web` | 运行选择、筛选、地图定位和证据详情 | 承担权威计算 |

## 数据与证据关系

```mermaid
erDiagram
    STUDY_AREA ||--o{ DATASET_VERSION : contains
    DATASET_VERSION ||--o{ ROAD_FEATURE : contains
    DATASET_VERSION ||--o{ DIFF_RUN : baseline_or_candidate
    DIFF_RUN ||--o{ ROAD_CHANGE : emits
    DATASET_VERSION ||--o{ VALIDATION_RUN : baseline_or_candidate
    VALIDATION_RUN ||--o{ VALIDATION_ISSUE : emits
    DATASET_VERSION ||--o{ GRAPH_RUN : baseline_or_candidate
    GRAPH_RUN ||--o{ GRAPH_ISSUE : emits
    GRAPH_RUN ||--o{ METRIC_RESULT : emits
    VALIDATION_RUN ||--o{ GATE_RESULT : aggregates
    GRAPH_RUN ||--o{ GATE_RESULT : aggregates
```

公开 `run_id` 使用 `gate_result.id`。API 只有在 validation 与 graph 关联到同一 `diff_run` 且版本对一致时才提供变化证据；否则返回 409，避免把无关差异错误地拼到门禁上。

## 运行拓扑

Compose 依赖链为 `db -> migrate -> seed -> api -> web`：

- `migrate` 与 `seed` 是成功后退出的一次性容器；seed 可重复执行且不会增加运行。
- `api` 在数据库迁移、seed 完成后启动，并通过 `/health` 验证数据库与 Alembic revision。
- `web` 用 Nginx 托管静态前端，并反向代理 `/api`、`/health`、`/docs` 和 `/openapi.json`。
- OSM 栅格是可选外部资源；核心证据来自 PostGIS，不依赖底图成功加载。

## 关键不变量

- 原始输入和阶段输出不原地覆盖；已有输出目录通常被视为可重复性错误。
- 版本、运行、问题和样本 ID 由输入身份与配置确定性生成。
- 每个阶段 manifest 记录项目版本、Git commit、dirty 状态和源码内容派生的 build identity；build identity 不改变阶段 UUID。
- 距离、覆盖和图计算使用研究区分析 CRS，交换与地图证据使用 WGS84。
- PostGIS 是已加载版本与 M2-M6 结果的唯一权威来源。
- API 与 Web 只读，计算由 CLI 显式触发。
