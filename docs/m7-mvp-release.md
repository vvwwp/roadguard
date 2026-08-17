# M7 MVP 发布验收

验收日期：2026-08-17。发布版本：`v0.1.0`。

## 交付

- README、架构、数据与许可、API、复现和已知限制文档；
- GitHub Actions 的离线/PostGIS 验收和完整 Compose 冒烟；
- 固定 demo manifest、黄金基准、性能快照和制品哈希；
- 三分钟中文演示脚本与 H.264/AAC 成片；
- `CHANGELOG.md`、版本发布说明、发布提交和 annotated tag。

## MVP 完成定义

| PLAN 第 16 节条件 | 证据 |
|---|---|
| 新环境可启动数据库、API 和 Web | `make mvp-smoke`；独立 Compose 项目验证 `db -> migrate -> seed -> api -> web` |
| 无网络黄金样例可在 CI 内端到端运行 | `.github/workflows/ci.yml` 的 `offline-mvp`；`make m7-ci` |
| 两个真实冻结道路版本完成全流程 | `docs/m0-acceptance.md` 至 `docs/m6-api-evidence-map.md` 记录 Heidelberg 4,806/4,979 条输入、UUID、计数与 API 结果 |
| 所有 MVP 规则有文档、单测和结构化证据 | `docs/m3-quality-rules.md`、`docs/m4-network-gate.md` 与对应 unit/integration tests |
| 网络影响使用固定样本并可重复 | 种子 `20260817`、最多 300 个 OD；M4 字节一致性测试与 M7 复算 |
| 门禁显示阈值、实际值、触发规则和配置哈希 | `gate_result`、API `/gate`、地图问题详情和 M4 集成测试 |
| 至少六类故障得到可复现评测 | 7 类、8 场景、9 个发生实例；`reports/m7/golden-benchmark.json` |
| 报告与 API 核心计数一致 | `tests/integration/test_m6_api.py` 对 `/report`、`/changes`、`/issues` 断言 |
| 地图定位变化、问题和网络影响 | M6 桌面/移动验收与本发布演示成片 |
| 数据许可、OSM 署名和依赖许可被记录 | `docs/data-and-licensing.md`、地图 attribution、`THIRD_PARTY_NOTICES.md` |
| README 首次运行路径在干净环境验证 | 隔离 Compose 项目、独立端口和新卷执行 `make mvp-smoke` |
| 已知限制、误报和不支持场景明确 | `docs/known-limitations.md` 与各阶段文档 |

## M6 复核结论

M6 的 lint、格式、mypy、离线测试、PostGIS 集成、前端生产构建与 Compose 健康链路均通过。复核发现 `make m6-smoke` 在容器重建后可能早于宿主端口就绪发起 `curl`；M7 将其修复为最多 60 秒的有界等待，并以 `make mvp-smoke` 作为发布入口。核心 API、数据库 schema 和 Web 证据语义没有改变。

MapLibre 生产 bundle 约 1.07 MB（gzip 约 290 kB）。Heidelberg 目标规模仍能流畅工作，因此 M7 不为发布形式引入拆包或 MVT 架构变化，该事项保留为已知限制和有数据门槛的扩展入口。

## 固定基准

`make m7-verify` 从当前 fixture 重新注入故障并执行 M2-M4。冻结结果为：

- 正常候选：0 个问题，`PASS`；
- 7 类故障，8 个场景，9 个发生实例；
- 9/9 匹配预期规则，匹配率 100%；
- 确定性场景、规则计数、ID、设置哈希和输入体量逐字段比较；
- 接受时耗时与峰值内存单独记录，不作为跨机器精确阈值。

## 发布验收命令

```bash
make m7-ci
make mvp-smoke
make m7-verify
```

另使用 Playwright 在 1440x900 真实浏览器中复核演示路径、截图和控制台，并使用 `ffprobe` 验证成片视频/音频流、分辨率和时长。

## 最终验证结果

- `make m7-ci`：Ruff、格式、mypy、50 个测试通过、2 个显式跳过、发布基准复算、OpenAPI 漂移检查、前端生产构建和 Compose 配置检查全部成功；两个跳过项分别需要实时 ohsome 网络和本地 Heidelberg 私有运行目录。
- 隔离 Compose：项目名 `roadguard_m7_clean` 使用独立端口和新卷完成迁移、三组 seed、API/Web 健康检查，`/api/runs` 返回总数 3；验收后隔离栈和卷已删除。
- 浏览器：1440x900 下复核 `PASS`、变化过滤、静态规则问题、`RG303` 网络问题、Swagger 和发布证据；产品页面无控制台错误，仅有无功能影响的 WebGL 软件渲染性能提示。
- 成片：`181.652` 秒，H.264 1920x1080 30 fps，AAC 单声道 24 kHz；文件 SHA-256 为 `0dfb60a31191a05e730999b67b234b20c1709d2d4d85a29432d79e38f21175ad`，字幕 SHA-256 为 `c970b2ec5f69f7aacbb3fdd554363524671edb1da8b5d1657e07a81c214d9883`。
- 文档：仓库内 Markdown 本地链接逐项检查，无缺失目标。
