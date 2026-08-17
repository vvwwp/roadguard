# RoadGuard

RoadGuard 是一个面向道路网络版本更新的可审计质量门禁。它比较同一区域的基准与候选道路版本，生成要素差异、质量问题、网络影响、`PASS/WARN/FAIL` 发布结论和可定位的地图证据。

`v0.2.0rc1` 是在 `v0.1.0` MVP 基础上的 M8 严格验证预发布版：修正真实数据暴露的规则边界，并用 Heidelberg 时间、Berlin 空间和 Seattle 空间 holdout 验证。当前定位是可用于小型城市道路更新批处理复核的开源预发布项目，不是可直接公网部署的生产服务。

![RoadGuard evidence review interface](docs/assets/roadguard-m8-evidence.png)

## 三分钟启动

需要 Docker Engine 24+ 与 Docker Compose v2。首次构建需要联网拉取镜像和依赖；应用运行和三组黄金 demo 不访问 ohsome。

```bash
make mvp-smoke
```

打开 <http://localhost:8080>。API 文档位于 <http://localhost:8080/docs>，健康检查位于 <http://localhost:8080/health>。

页面默认提供三组确定性运行：

| 场景 | 公开 run ID | 结论 | 证据 |
|---|---|---|---:|
| 正常候选 | `6f18f5d0-a3c3-59fe-bfa0-08caf9bae459` | `PASS` | 2 条变化、0 个问题 |
| 静态规则故障 | `85d70fc4-c2ac-51ab-86dc-8fa48d446856` | `FAIL` | 3 条变化、8 个问题 |
| 网络故障 | `008ab52a-d9a8-558b-ad83-b61982fcce80` | `FAIL` | 1 条变化、6 个问题 |

结束演示：

```bash
make mvp-down
```

端口、数据库账号和 Compose 项目名可通过环境变量覆盖，示例见 [.env.example](.env.example) 和 [复现指南](docs/reproduction.md)。

## 系统能力

- 获取并冻结 ohsome FullHistory，保存请求、许可、文件哈希和规范内容哈希。
- 将道路版本规范化为 GeoParquet，并事务化、幂等地导入 PostGIS。
- 识别新增、删除、几何/属性变化以及基于覆盖证据的拆分与合并。
- 执行 `RG001` 至 `RG203` 静态与拓扑规则，保存结构化问题和 WGS84 证据。
- 使用固定种子 OD 样本执行 `RG301` 至 `RG304` 网络影响与映射损失分析。
- 聚合阈值、实际值、触发规则和配置哈希，生成 `PASS/WARN/FAIL` 门禁。
- 用 issue ID、source ID、版本对、理由和身份哈希记录逐问题处置，不删除原始问题。
- 通过 `roadguard run` 编排全管线，并用 `roadguard report` 导出 JSON、CSV、Markdown。
- 注入七类确定性故障并生成按类型、规则、性能和误报复核组织的报告。
- 通过只读 FastAPI 和 MapLibre 页面复核运行、变化、问题与网络影响。

## 架构

```mermaid
flowchart LR
    A["ohsome FullHistory / frozen fixtures"] --> B["Immutable snapshots + manifests"]
    B --> C["Normalization + road filtering"]
    C --> D[("PostGIS versioned store")]
    D --> E["Feature diff"]
    D --> F["Validation rules"]
    D --> G["Graph impact"]
    E --> H["Quality gate"]
    F --> H
    G --> H
    H --> D
    D --> I["Read-only FastAPI"]
    I --> J["MapLibre evidence viewer"]
```

PostGIS 是 M1 至 M6 运行结果的权威存储；CLI 负责长时间计算，API 与 Web 只读。详细边界、数据模型和部署拓扑见 [架构说明](docs/architecture.md)。

## 本地开发与验收

需要 Python 3.11-3.13、[uv](https://docs.astral.sh/uv/)、Node.js 22 和 PostGIS 16。

```bash
uv sync --frozen --all-extras
docker compose up -d db
uv run alembic upgrade head
make m8-ci
```

`make m8-ci` 执行 Ruff、格式检查、mypy、全部离线/数据库测试、M8 基准与真实证据校验、冻结 OpenAPI 校验、前端构建和 Compose 配置检查。GitHub Actions 另起完整 Compose 栈，用真实 Chromium 覆盖桌面与移动端的运行选择、筛选、详情和 URL 状态恢复。

只重新生成或验证发布证据：

```bash
make m8-artifacts
make m8-verify
```

固定输入哈希、运行 ID、逐项复核和基准结果位于 [reports/m8](reports/m8)。M7 报告作为 `v0.1.0` 历史发布证据保留；当前 CI 使用 M8 engine contract 重算。

## 真实数据流程

首个案例为 Heidelberg `8.6034,49.3538,8.7414,49.4438`，冻结时间为 2024-01-01 与 2025-01-01。真实提取不进入 Git；已验收的两版分别含 4,806 与 4,979 条道路要素。

```bash
uv run roadguard acquire \
  --config config/m0.yaml \
  --area heidelberg \
  --out-dir .roadguard/runs/heidelberg-2024-2025

uv run roadguard normalize \
  --run-dir .roadguard/runs/heidelberg-2024-2025

uv run roadguard load \
  --normalized-dir .roadguard/runs/heidelberg-2024-2025/normalized
```

之后既可使用 `roadguard diff`、`validate`、`analyze-graph` 和 `gate` 显式执行各阶段，也可运行：

```bash
uv run roadguard run \
  --normalized-dir .roadguard/runs/heidelberg-2024-2025/normalized \
  --out-dir .roadguard/pipeline/heidelberg-2024-2025

uv run roadguard report \
  --run-id <gate-result-uuid> \
  --out-dir .roadguard/reports/heidelberg-2024-2025
```

完整命令、输出目录约束和干净环境复现步骤见 [复现指南](docs/reproduction.md)。

## 真实验证结论

| 数据集 | 规模 | 变化 | 原始问题 | 首跑 | 最终 |
|---|---:|---:|---:|---|---|
| Heidelberg 2024→2025 calibration | 4,806→4,979 | 1,898 | 99 | `FAIL` | `WARN`，31 个非阻断证据 |
| Heidelberg 2023→2024 holdout | 4,753→4,806 | 1,414 | 20 | `WARN` | `WARN` |
| Berlin 2024→2025 holdout | 15,233→15,732 | 5,411 | 87 | `FAIL` | `WARN`，4 个基线既存重复段被逐项降级 |
| Seattle 2024→2025 holdout | 8,956→9,114 | 7,168 | 27 | `WARN` | `WARN` |

原 Heidelberg 99 条问题已逐条复核：69 条为旧算法伪影、15 条合法编辑、15 条信息不足。三个 holdout 共 134 条候选问题，全部保留稳定身份和复核结论；Berlin 的 4 条 `RG201` 被确认是真实重复道路，但两版均已存在，因此原始问题保留、仅对该候选 gate 逐项降为 warning。详情见 [M8 真实验证](docs/m8-real-world-validation.md)。这些数字不是全体真实道路错误的 precision/recall；合成故障的 9/9 检出只用于回归测试。

## API 与界面

API 提供区域、版本、运行、变化、问题、指标、门禁和汇总报告查询。GeoJSON 接口支持稳定分页、bbox 与枚举筛选；无一致差异关联时返回明确的 `409 evidence_unavailable`，不会猜测其它运行。

- 人类可读契约：[docs/api.md](docs/api.md)
- 冻结 OpenAPI：[docs/openapi.json](docs/openapi.json)
- 在线 Swagger UI：<http://localhost:8080/docs>

界面支持运行、门禁状态、变化类型、问题阶段与严重度筛选，并把当前状态写入 URL。OSM 栅格失败时，中性背景和 PostGIS GeoJSON 证据仍可用。

## 发布材料

- [三分钟演示脚本](docs/demo-script.md)
- [三分钟演示成片](docs/assets/roadguard-mvp-demo.mp4)
- [v0.1.0 发布说明](docs/releases/v0.1.0.md)
- [M8 `v0.2.0rc1` 发布说明](docs/releases/m8-validation-hardening.md)
- [固定黄金基准](reports/m7/benchmark.md)
- [更新记录](CHANGELOG.md)

## 数据、许可与限制

项目代码采用 [MIT License](LICENSE)。真实道路数据来自 OpenStreetMap，经 HeiGIT ohsome 提取，遵循 ODbL 1.0，并要求显示 `© OpenStreetMap contributors`。黄金 fixture 是项目自建的合成网络，不是真实 OSM 提取。

数据边界、冻结哈希与署名见 [数据与许可](docs/data-and-licensing.md)，直接依赖许可证见 [第三方声明](THIRD_PARTY_NOTICES.md)。当前已在两个城市的小型区域验证，仍只面向批处理复核和距离权重道路图；误报模式与不支持场景见 [已知限制](docs/known-limitations.md)。安全问题见 [SECURITY.md](SECURITY.md)，贡献流程见 [CONTRIBUTING.md](CONTRIBUTING.md)。

完整范围和后续扩展入口见 [PLAN.md](PLAN.md)。
