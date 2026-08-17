# RoadGuard

RoadGuard 是一个面向道路网络版本更新的可审计质量门禁。系统接收同一地区的两个道路数据版本，生成结构化差异、质量退化、网络影响、发布结论和地图证据。

M0 至 M6 已通过验收：可重复数据链路、版本化导入、要素差异、拆分合并识别、十条基础质量规则、固定 OD 网络影响、`PASS/WARN/FAIL` 门禁、七类确定性故障评测，以及只读 API 和证据地图均已完成。下一入口是 M7 MVP 发布；完整范围和里程碑见 [PLAN.md](PLAN.md)，M6 证据见 [`docs/m6-api-evidence-map.md`](docs/m6-api-evidence-map.md)。

## 核心交付

- 可重复的数据获取、冻结、规范化和版本导入流程
- 道路要素级差异与数据集级变化指标
- 几何、属性、拓扑和网络影响验证规则
- 可配置的 `PASS / WARN / FAIL` 质量门禁
- 用于评测检测能力的七类合成故障注入器和基准报告
- FastAPI 查询接口和 MapLibre 证据地图
- Docker 化运行环境、自动化测试和基准报告

## M0 快速开始

需要 Python 3.11–3.13 和 [uv](https://docs.astral.sh/uv/)。

```bash
uv sync --all-extras
uv run roadguard --version
TMPDIR=/tmp uv run pytest
uv run roadguard probe-data --config config/m0.yaml --out reports/m0/probe.json
uv run roadguard acquire --config config/m0.yaml --area heidelberg --out-dir .roadguard/runs/heidelberg-2024-2025
```

真实 OSM/ohsome 数据只写入 `.roadguard/`，不会进入版本控制。重复获取时以 manifest 中的 `canonical_sha256` 判断 FullHistory 内容是否一致；每个物化快照另有 `file_sha256` 和 `canonical_sha256`。ohsome 响应 feature 顺序可能变化，因此 `raw_sha256` 不作为重复性判据。

启动 M0 的 PostGIS 容器：

```bash
docker compose up -d db
docker compose ps
```

`ROADGUARD_LIVE=1 make m0-live` 会运行需要外部网络的探查和两次 Heidelberg 获取；默认 CI 测试完全离线。

## M1 版本化导入

M1 将不可变 M0 run 规范化为 GeoParquet 并导入 PostGIS：

```bash
docker compose up -d db
uv run alembic upgrade head
uv run roadguard normalize --run-dir .roadguard/runs/heidelberg-2024-2025-m0-final2
uv run roadguard load --normalized-dir .roadguard/runs/heidelberg-2024-2025-m0-final2/normalized
uv run roadguard versions --area heidelberg
```

导入支持重复运行，按确定性版本 UUID 和内容哈希去重；`roadguard feature` 和
`roadguard features` 提供稳定 source id、bbox、道路等级和分页查询。M1 契约和验收
记录见 [`docs/m1-versioned-import.md`](docs/m1-versioned-import.md)。

## M2 差异引擎

M2 从 PostGIS 中读取两个已导入版本，按稳定 ID 和投影几何重叠匹配道路，持久化
`diff_run` / `road_change`，并导出统一、前版和后版三个 GeoJSON 证据图层：

```bash
uv run alembic upgrade head
make m2-real
```

Heidelberg 真实验收识别 1,898 个变化组，其中 112 个拆分、11 个合并；拆分合并占
变化组 6.48%，超过计划规定的 5% 实现门槛。阈值、人工复核样本、结果和限制见
[`docs/m2-diff-engine.md`](docs/m2-diff-engine.md)。

## M3 质量规则

M3 运行 `RG001` 至 `RG203`，将问题持久化到 `validation_run` / `validation_issue`，并导出 JSON 和 GeoJSON 证据。阈值和道路等级白名单冻结在 `config/m0.yaml`：

```bash
uv run alembic upgrade head
uv run roadguard validate \
  --baseline-version-id <baseline-uuid> \
  --candidate-version-id <candidate-uuid> \
  --out-dir .roadguard/m3/validation-v1
make m3-integration
```

黄金正常版本产生 0 个问题；故障版本稳定触发非法道路等级 `RG101` 和重复道路 `RG201`。每条记录包含规则、严重度、关联 source ID、实际值、期望值和 WGS84 证据几何。规则范围、初始严重度和验收结果见 [`docs/m3-quality-rules.md`](docs/m3-quality-rules.md)。

## M4 网络影响与门禁

M4 直接从规范化道路构建保留 source ID 的有向多重图，以固定种子选择基准可达 OD 对，运行 `RG301` 至 `RG303` 并聚合 M3/M4 结果：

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
make m4-integration
```

只删除 `way/1005` 的黄金故障保持 M3 `PASS`，但在 56 个固定可达 OD 对中产生 5 个显著绕行；`RG303` 回溯到该 source ID 并使最终门禁 `FAIL`。图运行、指标、问题和门禁均持久化，重复运行导出字节一致。阈值、制品和限制见 [`docs/m4-network-gate.md`](docs/m4-network-gate.md)。

## M5 故障评测

`inject-faults` 不修改输入候选版本，在新目录生成七类单故障和一个默认有限组合：删除关键连接边、端点平移断点、复制道路段、翻转单行、非法道路等级、删除关键属性和异常几何位移。每个故障记录唯一 ID、种子、目标 source ID、预期规则和参数。

```bash
uv run roadguard inject-faults \
  --candidate tests/fixtures/golden/candidate-normal.geojson \
  --out-dir .roadguard/m5/faults-golden \
  --analysis-crs EPSG:32631 \
  --no-combination
uv run roadguard benchmark \
  --baseline tests/fixtures/golden/baseline.geojson \
  --fault-dir .roadguard/m5/faults-golden \
  --out-dir .roadguard/m5/evaluation-golden \
  --analysis-crs EPSG:32631 \
  --study-bbox=-0.01,-0.01,0.03,0.03 \
  --manual-review tests/fixtures/golden/m5-normal-review.json
```

评测报告包含按故障类型和规则的检出率、注入到问题记录的匹配率、正常版本问题数、误报复核摘要、各阶段与全管线耗时、Python 峰值内存、数据量和可选 PostgreSQL 数据库大小。合成故障结果用于验证已知退化，不宣称真实错误的 precision/recall；完整结果和限制见 [`docs/m5-fault-evaluation.md`](docs/m5-fault-evaluation.md)。

## M6 API 与证据地图

一条命令会启动 PostGIS、迁移、三组确定性 demo、FastAPI 和 MapLibre Web：

```bash
make m6-up
```

打开 <http://localhost:8080>；API 文档位于 <http://localhost:8080/docs>。迁移与 seed 不需要手工执行，重复启动不会增加 demo 运行。可用 `make m6-smoke` 复验健康检查和首个运行查询，结束后运行 `make m6-down`。

证据地图支持运行与门禁状态选择、变化/规则/严重度/阶段过滤、URL 状态恢复、GeoJSON 分页加载和点击详情。OSM 栅格不可用时，中性背景和 PostGIS 证据仍可查看。接口契约、固定运行 ID、Compose 验收与 Heidelberg 目标规模结果见 [`docs/m6-api-evidence-map.md`](docs/m6-api-evidence-map.md)。

## 范围原则

- MVP 只处理一个小型城区、可通行道路和少量冻结版本。
- 先完成批处理和可验证结果，再考虑实时、分布式或机器学习能力。
- 每项功能必须服务于数据版本审计、质量判断或求职作品展示。
- 可选扩展只有在 MVP 达到发布标准后才进入开发。

## 数据来源与限制

首个案例使用 Heidelberg 的约 10 km × 10 km 区域，冻结时间为 2024-01-01 和 2025-01-01。道路过滤限定机动车网络及 `service=alley`，仅保留线状 OSM way。

数据通过 ohsome 的 `/elementsFullHistory/geometry` 获取，并使用 `validFrom <= timestamp < validTo` 物化快照。当前环境中 ohsome `/elements/geometry` 返回 HTTP 403，因此 M0 明确使用 FullHistory，不在运行时静默切换数据源。

提取数据遵循 ODbL 1.0 和 OSM/HeiGIT 署名要求，详见 [`docs/m0-data-probe.md`](docs/m0-data-probe.md)。
