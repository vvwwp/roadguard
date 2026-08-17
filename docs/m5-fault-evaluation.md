# M5 故障评测

## 契约

M5 使用 `m5-fault-injector/v1` 和 `m5-fault-injection/v1`。输入候选 GeoJSON 只读，注入输出写入一个必须不存在的新目录；源文件的文件哈希和规范化内容哈希都会写入清单并在结束时复核。

七类单故障为：

| 类型 | 目标变化 | 预期问题 |
|---|---|---|
| `delete_critical_edge` | 从固定 OD 最短路频次中选择并删除一条关键道路 | `RG303_SMALL_EDIT_LARGE_IMPACT` |
| `shift_endpoint` | 将共享端点垂直平移 0.75 m | `RG202_NEAR_MISS_ENDPOINT` |
| `duplicate_segment` | 复制道路并分配确定性新 source ID | `RG201_DUPLICATE_SEGMENT` |
| `flip_oneway` | 翻转显式单行方向 | `RG102_ONEWAY_TRANSITION` |
| `invalid_road_class` | 替换为配置外道路等级 | `RG101_ROAD_CLASS_VALID` |
| `remove_key_attribute` | 删除足够多的 `name`、`oneway` 或 `maxspeed` 使完整度跨过阈值 | `RG103_ATTRIBUTE_REGRESSION` |
| `displace_geometry` | 以确定性角度施加大幅米制位移 | `RG003_COORDINATE_BOUNDS` |

每个故障记录唯一 UUID、种子、目标 source ID、生成 source ID（如有）、预期规则和参数。默认另生成 `shift_endpoint + invalid_road_class` 的有限组合；可用 `--no-combination` 关闭。

## 运行与制品

```bash
make m5-integration
```

黄金样例的命令见 [README](../README.md)。注入目录包含 `normal.geojson`、每个场景的 GeoJSON、`manifest.json`；评测目录包含：

- `summary.json`：机器可读的场景、规则、误报和性能结果；
- `results.csv`：每个故障到问题记录的匹配结果；
- `report.md`：评审用摘要；
- `manifest.json`：基线、注入清单和报告制品哈希。

## 黄金结果

`tests/fixtures/golden/baseline.geojson` 与 `candidate-normal.geojson` 的离线评测包含 7 个单故障和 1 个双故障组合，共 9 个故障发生实例。七类故障按目标 source ID 匹配到预期问题记录，注入到问题记录匹配率为 `100%`；未注入的正常候选版本产生 `0` 个 M3/M4 问题，误报状态为 `not_required_no_findings`。

报告也保留每个阶段（规范化、差异、验证、图分析、门禁）和全管线耗时、Python `tracemalloc` 峰值、输入字节数与特征数。传入 `--database-url` 时额外读取 `pg_database_size(current_database())`；离线黄金评测不连接数据库，因此该字段诚实标为 `not_measured`。

## 能力边界

评测把“检出”定义为：预期规则产生问题，且问题证据中的 source ID 与注入目标重叠。未声明的故障类型、真实编辑意图和所有真实数据错误不在评测范围内；M2 的差异记录也不会自动算作 M3/M4 问题。因而这些结果用于验证已知退化的可发现性，不是完整真实错误的 precision/recall 估计。正常版本的人工复核摘要通过 `--manual-review` 提供；无问题时使用 `not_required_no_findings`，不会伪造人工确认。
