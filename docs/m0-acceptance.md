# M0 验收记录

验收日期：2026-08-16。

## 结论

M0 已通过验收。仓库骨架、三地数据探查、Heidelberg 冻结输入、无网络黄金样例、
重复获取和 PostGIS 运行环境均满足 `PLAN.md` 中的完成条件。下一里程碑为 M1
版本化导入。

## 验收命令

```bash
make test
make lint
make format-check
make compose-config
make m0-live
docker compose ps
```

结果：M0 基线测试 `10 passed, 1 skipped`；当前完整测试套件为 `18 passed, 3 skipped`；
联网 M0 集成测试 `1 passed`；Ruff、mypy、格式和 Compose 配置检查通过；PostGIS 容器健康。

## 冻结运行

本地冻结目录为 `.roadguard/runs/heidelberg-2024-2025-m0-final2`，按仓库策略不进入
版本控制。其 manifest 记录：

| 产物 | 要素数 | 文件 SHA-256 | 规范内容 SHA-256 |
|---|---:|---|---|
| FullHistory | - | `7cf862ab02419764711f17b36a4601112c66e3e0bd191c2e8b8a0f2307159f39` | `1d6639e547018eb43a881c521556b2d384c4bbf0b81c267d6b7143e0d31c4223` |
| baseline | 4,806 | `2593e2c7f2c07af2d711e0b581687b2d390b6f75c464826076b8bbc87c263af2` | `1df91f4bf6d3325afee5f239a48d13c67c29f2e3790232d4571f3d1b7ffd7fac` |
| candidate | 4,979 | `7ab09c3eb754c49ac580939ed48287d8090299df90a30adbe16329bd84db2e11` | `26f38afcc5da9d9ec0b835a34d3e5ace95c88d7ba2a61e1d485e6082d45aad0e` |

ohsome 可能改变原始 feature 顺序，因此 FullHistory 的文件哈希不是重复性身份。验收以
规范内容哈希为准，并额外确认当前物化器生成的 baseline/candidate 文件在两次获取间
字节级一致。

## 已知限制

- 本环境访问 ohsome `/elements/geometry` 返回 HTTP 403；M0 按 ADR-0001 固定使用
  `/elementsFullHistory/geometry`，不会静默切换数据源。
- `.roadguard/` 中较早的 ignored 运行可能由旧实现生成，不能替代上述 final 运行作为
  M1 验收输入。
- 真实 OSM 提取不进入仓库；默认测试使用无网络黄金样例。
