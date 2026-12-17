# 效率分布 JSON 契约（motor-design-calc / loss-efficiency）

> 契约标识：`schema = "motor-design-calc/efficiency-map/v1"`
> 适用命令：`python scripts/motor_calc.py loss-efficiency ... --json` 或 `--out-json <file>`
> 设计目标：稳定字段、明确单位、网格行列语义清楚，供后续「效率分布热力图预览小组件」直接消费。
> 口径变更（删除字段、改语义、改单位）必须升版本号（`schema` 后缀 `v2` 等），不得静默改 `v1`。

## 1. 顶层结构

| 字段 | 类型 | 必有 | 说明 |
|---|---|---|---|
| `schema` | string | 是 | 固定 `motor-design-calc/efficiency-map/v1` |
| `tool` | string | 是 | `motor-design-calc` |
| `version` | string | 是 | 工具版本（如 `1.0.0`） |
| `command` | string | 是 | 固定 `loss-efficiency` |
| `model` | string | 是 | 固定 `simplified-analytical-loss-model` |
| `disclaimer` | string | 是 | 固定中文声明：简化解析模型估算，不能替代实测效率 map 或有限元仿真 |
| `metadata` | object | 是 | 见 §2 |
| `inputs` | object | 是 | 全部输入回显（含单位后缀或约定见字段名），见 §3 |
| `units` | object | 是 | 各物理量单位字典，见 §4 |
| `speed_rpm` | number[] | 是 | 转速网格，长度 = `metadata.grid_shape.speed_points`，按输入顺序 |
| `torque_nm` | number[] | 是 | 转矩网格，长度 = `metadata.grid_shape.torque_points`，按输入顺序 |
| `efficiency_pct` | (number\|null)[][] | 是 | 效率网格 `%`，形状 `[speed][torque]`；不可达或零转矩点为 `null` |
| `feasible` | boolean[][] | 是 | 工况点是否在模型约束内可达，同形状；零转矩点可为 `true`（效率仍为 `null`） |
| `phase_current_a` | (number\|null)[][] | 是 | 相电流幅值（峰值）网格，单位 A；`null` 同上 |
| `current_angle_deg` | (number\|null)[][] | 是 | 电流角 β（自 q 轴转向 −d 轴）网格，单位 °；`null` 同上 |
| `losses` | object | 是 | 各损耗/功率网格，见 §5 |
| `limits` | object | 是 | 约束与统计摘要，见 §6 |
| `assumptions` | string[] | 是 | 模型假设与简化列表（中文） |
| `warnings` | string[] | 是 | 警告与提示列表（可为空数组） |
| `not_evaluated` | string[] | 是 | 未评估项列表（可为空数组） |

## 2. `metadata`

| 字段 | 类型 | 说明 |
|---|---|---|
| `generated_at` | string | UTC 时间，`YYYY-MM-DDTHH:MM:SSZ` |
| `motor_type` | string | `"spm"`（Ld≈Lq）或 `"ipm"`（Ld≠Lq） |
| `grid_shape` | object | `{"speed_points": int, "torque_points": int}` |
| `grid_layout` | string | 固定说明：`speed_rpm[i] × torque_nm[j]；所有二维网格均为 [i][j] 行优先（行=转速，列=转矩）` |

**网格语义**：`efficiency_pct[i][j]` 对应 `speed_rpm[i]` 与 `torque_nm[j]` 的工况点。
所有二维网格（`efficiency_pct`、`feasible`、`phase_current_a`、`current_angle_deg`、`losses.*`）形状一致，均为
`len(speed_rpm)` 行 × `len(torque_nm)` 列。

## 3. `inputs`（字段稳定回显）

| 字段 | 单位/取值 | 说明 |
|---|---|---|
| `pole_pairs_p` | - | 极对数 p |
| `poles_2p` | - | 极数 2p |
| `rs_ohm_at_temp_c` | Ω | 温度修正后相电阻 R(T) |
| `rs_ref_ohm` | Ω | 参考温度下相电阻 |
| `ref_temp_c` | ℃ | 电阻参考温度 |
| `temp_c` | ℃ | 绕组工作温度 |
| `alpha_cu_per_k` | 1/K | 铜电阻温度系数 |
| `ld_h`, `lq_h` | H | d/q 轴电感 |
| `flux_wb` | Wb | 永磁磁链 ψf |
| `dc_bus_v` | V 或 `null` | 直流母线电压（未给为 `null`，此时 `limits.voltage_constrained=false`） |
| `current_limit_a` | A（峰值）或 `null` | 电流极限（未给为 `null`） |
| `speeds_rpm` | rpm[] | 与 `speed_rpm` 相同 |
| `torques_nm` | N·m[] | 与 `torque_nm` 相同 |
| `iron_loss_ref_w` | W 或 `null` | 铁损基准点损耗（未给为 `null`，铁损按 0） |
| `iron_loss_ref_rpm` | rpm 或 `null` | 铁损基准点转速 |
| `iron_loss_eddy_fraction` | 0..1 | 涡流占比 s_eddy |
| `iron_loss_hyst_exponent` | - | 磁滞指数 γ |
| `friction_torque_nm` | N·m | 恒定摩擦转矩 |
| `windage_coeff_nm_s2` | N·m·s² | 风阻系数 |
| `stray_loss_pct` | % of P_out | 杂散损占输出功率百分比 |

## 4. `units`

固定字典（消费方可直接展示）：

```json
{
  "speed": "rpm",
  "torque": "N*m",
  "efficiency": "%",
  "current": "A_peak",
  "angle": "deg",
  "loss": "W",
  "power": "W"
}
```

> 电流一律为相电流**峰值（幅值）**；`phase_current_a` 为 √(id²+iq²) 的峰值。

## 5. `losses`（每个均为二维数组 `[speed][torque]`，元素 number 或 `null`）

| 字段 | 单位 | 含义 |
|---|---|---|
| `copper_w` | W | 定子铜损 P_cu = 1.5·R(T)·(id²+iq²) |
| `iron_w` | W | 铁损（两项基准缩放模型）；未给基准点时为 0 |
| `mechanical_w` | W | 机械损（摩擦 + 风阻） |
| `stray_w` | W | 杂散损 = stray_loss_pct/100 × P_out |
| `input_w` | W | 输入功率 P_in = P_out + 全部损耗 |
| `output_w` | W | 输出机械功率 P_out = T·ω_m（零转矩点为 0） |

不可达工况点（`feasible=false`）对应的所有 `losses.*` 元素为 `null`；零转矩点（`T=0`）各损耗照常计算、
`efficiency_pct` 为 `null`、`output_w=0`。

## 6. `limits`

| 字段 | 类型 | 说明 |
|---|---|---|
| `vmax_phase_peak_v` | number\|null | V_max = V_dc/√3（相电压峰值）；无 V_dc 时为 `null` |
| `current_limit_a` | number\|null | 电流极限（峰值 A） |
| `voltage_constrained` | boolean | 是否施加了电压极限（给了 `--dc-bus-v`） |
| `current_constrained` | boolean | 是否施加了电流极限（给了 `--current-limit-a`） |
| `infeasible_points` | int | `feasible=false` 的网格点数（不含零转矩点） |
| `max_efficiency_pct` | number\|null | 网格内所有非空效率的最大值；无有效点时为 `null` |

## 7. 数值与空值约定

- 所有数值为 JSON number（有限数），不会出现 `NaN`/`Infinity`；无效/不可达/不适用一律为 `null`；
- 效率 `%` 保留 4 位小数；电流/角度/损耗保留 4 位小数；网格点数值保持输入原值（整数或浮点）；
- 不可达点原因汇总在 `warnings`（中文），不改变 JSON 结构；
- 零转矩点：`feasible` 通常为 `true`（转速/电压在模型内可维持时为 `true`），`efficiency_pct=null`；
  热力图组件应把 `null` 渲染为空白/斜纹/“—”，不得当 0 处理。

## 8. 最小示例（节选，2×3 网格）

```json
{
  "schema": "motor-design-calc/efficiency-map/v1",
  "tool": "motor-design-calc",
  "version": "1.0.0",
  "command": "loss-efficiency",
  "model": "simplified-analytical-loss-model",
  "disclaimer": "简化解析模型估算，不能替代实测效率 map 或有限元仿真。",
  "metadata": {
    "generated_at": "2026-12-18T00:00:00Z",
    "motor_type": "ipm",
    "grid_shape": {"speed_points": 2, "torque_points": 3},
    "grid_layout": "speed_rpm[i] × torque_nm[j]；所有二维网格均为 [i][j] 行优先（行=转速，列=转矩）"
  },
  "inputs": {"pole_pairs_p": 4, "poles_2p": 8, "flux_wb": 0.08, "dc_bus_v": 400, "current_limit_a": 250},
  "units": {"speed": "rpm", "torque": "N*m", "efficiency": "%", "current": "A_peak", "angle": "deg", "loss": "W", "power": "W"},
  "speed_rpm": [1000, 3000],
  "torque_nm": [0, 25, 50],
  "efficiency_pct": [[null, 89.49, 88.93], [null, 90.82, 92.83]],
  "feasible": [[true, true, true], [true, true, true]],
  "phase_current_a": [[0.0, 51.18, 98.32], [0.0, 51.18, 98.32]],
  "current_angle_deg": [[0.0, 10.34, 17.55], [0.0, 10.34, 17.55]],
  "losses": {
    "copper_w": [[0.0, 117.87, 435.01], [0.0, 117.87, 435.01]],
    "iron_w": [[66.67, 71.66, 85.62], [300.0, 322.46, 385.28]],
    "mechanical_w": [[104.72, 104.72, 104.72], [314.16, 314.16, 314.16]],
    "stray_w": [[0.0, 13.09, 26.18], [0.0, 39.27, 78.54]],
    "input_w": [[171.39, 2925.33, 5887.52], [614.16, 8647.74, 16920.95]],
    "output_w": [[0.0, 2617.99, 5235.99], [0.0, 7853.98, 15707.96]]
  },
  "limits": {
    "vmax_phase_peak_v": 230.94,
    "current_limit_a": 250,
    "voltage_constrained": true,
    "current_constrained": true,
    "infeasible_points": 0,
    "max_efficiency_pct": 92.83
  },
  "assumptions": ["简化解析模型估算，不能替代实测效率 map 或有限元仿真"],
  "warnings": [],
  "not_evaluated": ["实测效率 map / 有限元电磁-损耗联合仿真（本工具仅为估算）"]
}
```

> 完整样例见仓库 `output/example_loss_efficiency.json`。示例中的数值为演示用公开通用参数，
> 实际消费时应从输出目录读取最新生成文件，不要硬编码示例数值。

## 9. 消费端（热力图预览小组件）建议

- 横轴 `torque_nm`、纵轴 `speed_rpm`，单元格取值 `efficiency_pct[i][j]`；
- 色标范围建议取 `[min(eff), max(eff)]`（跳过 `null`），并标注单位 `%`；
- 悬停信息可从 `phase_current_a[i][j]`、`current_angle_deg[i][j]`、`losses.*` 取明细；
- 必须展示顶层 `disclaimer` 与 `warnings`，不得把 `null` 显示为 0%；
- 若 `limits.voltage_constrained` 或 `current_constrained` 为 `false`，界面应提示“未施加电压/电流极限，结果偏乐观”。

## 10. 同源 CSV 输出（`--out-csv`）

表头固定：

```text
speed_rpm,torque_nm,feasible,efficiency_pct,phase_current_a,current_angle_deg,copper_loss_w,iron_loss_w,mechanical_loss_w,stray_loss_w,input_power_w,output_power_w
```

- 每个工况点一行，行顺序：外层 `speed_rpm`、内层 `torque_nm`（与 JSON 网格顺序一致）；
- 不可达点 `feasible=false`，其余数值列留空；零转矩点 `efficiency_pct` 留空。
