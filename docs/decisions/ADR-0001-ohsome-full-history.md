# ADR-0001：M0 使用 ohsome FullHistory 作为真实数据源

## 状态

已接受（M0）。

## 背景

RoadGuard 需要在固定时间点生成两个可重复的道路版本。ohsome 提供普通快照和 FullHistory 提取接口，但当前环境请求 `/elements/geometry` 返回 HTTP 403；`/elementsFullHistory/geometry` 可返回包含 `validFrom`、`validTo` 和版本元数据的 GeoJSON。

## 决策

M0 直接使用 `/elementsFullHistory/geometry`，查询从基准时间到候选时间后一天的闭合范围。快照通过半开区间规则 `validFrom <= t < validTo` 物化。运行时不自动切换到其他历史数据源。

原始响应保存到本地；规范化 feature 排序后计算 `canonical_sha256`，作为重复获取的内容身份。原始响应的 `raw_sha256` 仅用于审计。

## 后果

- 可以从一次历史响应重建两个冻结版本，避免依赖普通快照端点。
- FullHistory 响应可能较大，并且 feature 顺序不稳定，需要本地原始文件和规范化哈希。
- 如果 FullHistory 端点不可用，M0 应失败并显示诊断，而不是未审查地换用 PBF 或其他来源。
- 后续 M1 仍需把物化快照导入版本化存储，并保留 source-to-normalized 映射。
