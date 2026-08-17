# M8 真实世界验证与开源验收

日期：2026-08-17

M8 的目标是验证判断边界、复核真实问题并让外部使用路径可重复，而不是扩大功能清单。严格执行补充形成 `v0.2.0rc1`：原始 OSM FullHistory 和 GeoParquet 保留在本地 `.roadguard/`，仓库只提交配置、内容哈希、计数、issue 身份、阶段 manifest 哈希和可重建命令。

## 验收总览

| 工作包 | 证据 | 结果 |
|---|---|---|
| 规则与图语义 | `tests/unit/test_validation_rules.py`、`tests/unit/test_graph_engine.py`、迁移 `0005_m8` | 通过 |
| 99 条 calibration 逐项复核 | `reports/m8/heidelberg-2024-2025-original-review.json` | 99/99 有稳定身份和结论 |
| 时间与空间 holdout | `reports/m8/real-world-validation.json`、`reports/m8/holdout-review.json` | 三个首跑、最终管线和报告均可追溯 |
| 实际使用与审计 | `roadguard run/report`、`src/roadguard/build.py`、处置 JSON | 通过 |
| 开源就绪 | `.github/workflows/ci.yml`、`scripts/browser_smoke.sh`、README/贡献/安全材料 | 通过 |

## 规则修正

- `RG003_COORDINATE_BOUNDS` 从“完整 geometry 必须被 bbox 覆盖”改为“geometry 与研究区缓冲相交”；合法跨界 way 不再误报，完全偏离研究区仍报错。
- `RG201_DUPLICATE_SEGMENT` 使用双向、对称且有界的覆盖率，flat buffer cap，显式 `layer/bridge/tunnel` 差异豁免。覆盖率和 overlap 输出限制在 `[0,1]`。
- 合法的 `RG102_ONEWAY_TRANSITION` 方向变化为 warning；非法枚举仍是 error。
- `RG304_SAMPLE_MAPPING_LOSS` 把无法映射的 OD 锚点留在请求分母中，默认 5% 阈值，至少产生 warning，并保留排除样本 ID。
- 对应 engine/contract 版本升级为 `m8-validation/v3`、`m8-graph/v2`、`m8-gate/v2`，并用 `0005_m8` 更新数据库 rule-id 约束。

## Calibration：Heidelberg 2024→2025

原 M7 首跑保留 99 条问题：`62 RG003`、`7 RG201`、`16 RG004`、`8 RG102`、`6 RG202`，gate 为 `FAIL`。逐项复核分类为：

- 69 条 `algorithm_artifact`：旧 AOI 或覆盖率契约伪影；
- 15 条 `legitimate_edit`：含 OSM changeset、survey/local knowledge 或明确施工说明；
- 15 条 `insufficient_information`：证据不足以确认 defect 或 false positive，保留为非阻断 warning。

修正后的 final pipeline manifest 位于 `.roadguard/m8/heidelberg-2024-2025-pipeline-final-rc1/`（真实数据不入 Git），gate `54ac6da3-b256-59dc-8d2d-0c5b9aa464fb` 为 `WARN`：30 条 validation warning、1 条 `RG304` warning，报告计数为 1,898 changes / 31 issues。原始 99 条没有被删除或重写。

`fb05c5a8-d5a6-5a6b-9747-1ef8a5052f3f` 是 build provenance 接入前的 reviewed gate；`54ac6da3…` 是最终 contract 和 build identity 下的可复建 gate，二者差异记录在 `reports/m8/real-world-validation.json`。

## Holdout 结果

### Heidelberg temporal holdout

配置：`config/m8-heidelberg-2023-2024.yaml`，2023-01-01→2024-01-01，4,753→4,806 features。

- 首跑：gate `6c3ee264-ae3b-5c7c-a612-d594e8fee72b`，`WARN`，1,414 changes / 20 issues；19 validation warnings + 1 mapping-loss warning。
- final：`roadguard run` gate `7ec92b1f-2df2-534b-a229-463ef99bd4c7`，`WARN`，相同核心计数。
- 20 条问题逐项保留稳定 issue ID；没有 error，因此没有通过放宽阈值来改变 holdout。

### Berlin spatial holdout

配置：`config/m8-berlin-2024-2025.yaml`，2024-01-01→2025-01-01，15,233→15,732 features。

- 首跑：gate `7f9216ec-b49e-52bb-a5ef-de3e6bfbbb40`，`FAIL`，5,411 changes / 87 issues；4 条 `RG201` error、82 条 validation warning、1 条 `RG304` warning。
- 复核：4 对完全重叠 way 已在 frozen baseline 中存在，几何和 source ID 均可由数据库版本记录核对。它们是 confirmed issue，但不是该 candidate 新引入的退化。
- 处置文件 `reports/m8/berlin-2024-2025-dispositions.json` 绑定 baseline/candidate、stage、issue UUID、规则、source IDs、理由和身份哈希；动作是 `downgrade_to_warning`，不删除数据库原始 issue。
- final：`roadguard run` gate `805b9317-e001-5612-9877-f1811677402d`，`WARN`，原始计数仍为 87，summary 同时记录 `raw_severity_counts.error=4`、`disposition_count=4`、`downgraded_finding_count=4`。

首跑 `FAIL` 和最终 `WARN` 都有独立 gate、report 与 manifest，未覆盖首跑证据，也没有修改全局 RG201 阈值。

### Seattle spatial holdout

配置：`config/m8-seattle-2024-2025.yaml`，2024-01-01→2025-01-01，8,956→9,114 features。

- 首跑：gate `51edacd6-224c-55d1-9735-2f197b3bc413`，`WARN`，7,168 changes / 27 issues；26 validation warnings + 1 mapping-loss warning。
- final：使用同一冻结输入和相同配置重跑，gate ID 与核心计数保持不变，`WARN`；没有处置、阈值修改或人工删除。
- 首跑 pipeline 保留在 `.roadguard/m8/holdout-seattle-2024-2025-pipeline-first/`，final pipeline 保留在 `.roadguard/m8/holdout-seattle-2024-2025-pipeline-final/`。

## 运行与报告审计

`roadguard run` 支持已导入版本 UUID 对或 `--normalized-dir`，顺序执行 diff→validate→graph→gate，`FAIL` 返回退出码 1，`PASS/WARN` 返回 0。`roadguard report` 复用 API `run_report` 查询，生成 `report.json`、`report.csv`、`report.md`，测试验证 counts 与 API 的 `page.total` 一致。

每个最终阶段 manifest 写入项目版本、Git commit、dirty 状态、源码内容派生的 `build_identity_sha256`、配置/engine contract 和输入制品哈希。M8 `v0.2.0rc1` 的 calibration 与三个 holdout final pipeline 均验证为 `git_dirty=false`，并共享干净提交 `a94db34c` 的 build identity。build identity 不参与阶段 UUID，所以同一干净构建重复运行仍保持确定性；dirty 状态和 identity 会被审计记录。

## 自动化验收

已执行并通过：

```bash
make m8-ci
COMPOSE_PROJECT_NAME=roadguard_m8_clean ROADGUARD_WEB_PORT=18080 \
  ROADGUARD_DB_PORT=15432 make mvp-smoke
TMPDIR=/tmp ROADGUARD_BROWSER_URL=http://127.0.0.1:18080 \
  scripts/browser_smoke.sh
COMPOSE_PROJECT_NAME=roadguard_m8_clean \
  docker compose down --volumes
```

CI 的 Chromium CLI 冒烟覆盖桌面和 390×844 移动视口：运行选择、问题阶段/严重度筛选、证据详情、URL 状态恢复、移动端无水平溢出和控件边界。`docs/assets/roadguard-m8-evidence.png` 是该流程生成的实际桌面截图。

## Claim boundary and residual risk

M8 synthetic benchmark 是 8 个场景、9 个声明 fault occurrence，9/9 检出；这不是所有真实道路错误的 precision/recall。真实 holdout 的 20、87 和 27 条 finding 是候选异常与复核证据，不是自动修复建议；其中 `insufficient_information` 是基于冻结几何和标签的保守 triage，不是独立金标准标签。当前图仍使用距离权重、固定 OD、无转向限制；缺失层级标签、复杂立交、整城规模、增量计算、认证、高可用、备份和公网部署仍不支持。

证据包清单和验证命令：

```bash
make m8-verify
```

该命令会校验 99 条 calibration、134 条 holdout、三个 holdout 的首跑/最终状态、clean build provenance、处置计数、有界 ratio、M8 黄金基准、全部报告哈希和冻结 OpenAPI。
