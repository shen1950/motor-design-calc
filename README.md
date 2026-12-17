# motor-design-calc

面向电机 / 电驱动设计的**纯公式速算工具包**（本地 Agent Skill + 玻尔·科学空间云端 Skill + 公开 GitHub 作品）。
一个 Skill 内包含 6 个计算子命令，零第三方依赖（仅 Python 3 标准库），统一 CLI 输出 Markdown 表格与结构化 JSON，适合方案阶段的量级估算、教学与科研辅助。

> **重要边界**：所有结果均为简化解析模型估算，**不能替代有限元仿真（FEA）、样机台架测试、标准试验或最终选型确认**。
> 公式出处、适用条件与常见误用见 [`references/formulas.md`](references/formulas.md)。

## 6 个子命令

| 子命令 | 作用 | 关键输出 |
|---|---|---|
| `slot-pole-winding` | 极槽配合与绕组核算 | 每极每相槽数 q（整数/分数槽及分母）、极距、槽距角、单元电机 t=gcd(Q,p)、分布/短距/绕组系数、奇次谐波绕组系数、齿谐波、齿槽转矩阶次 LCM(Q,2p) |
| `force-wave` | 径向电磁力波阶次速查 | 定子/转子空间谐波（带符号极对数阶次与转向）、力波阶次 \|μ±ν\| 与频率系数/Hz、机械阶次、给定模态频率时的共振转速候选；未给模态频率时只给阶次-频率关系 |
| `torque-ripple` | 转矩脉动阶次与 5/7 次谐波电流注入估算 | 注入前后 6k 次转矩脉动（% 平均转矩）、抑制率、理想 5/7 次注入幅值/相位、齿槽转矩阶次与占额定百分比（**估算，不是有限元仿真**） |
| `drive-matching` | 外特性与工况匹配选型 | 整车工况 → 阻力分项、电机需求转速/转矩/功率、超速/超扭/持续转矩/功率/弱磁风险、速比可行区间与候选速比；直接工况 → MTPA、基速、空载基速、特征电流、弱磁区判定、电压极限 |
| `control-init` | 控制参数初值 | 电流环 d/q 轴 PI（Kp/Ki/离散项/Ti/电压限幅）、速度环 PI、MTPA 角与 id/iq、电压极限椭圆、基速与弱磁边界、特征电流、电流极限下最高转速估算 |
| `loss-efficiency` | 损耗与效率分布估算 | 转速-转矩网格效率表（Markdown/CSV/JSON）、铜损/铁损/机械损/杂散损明细、电流与电流角、可行性与极限统计（**简化解析模型估算**） |

## 目录结构

```text
motor-design-calc/
├── SKILL.md                                    # Skill 说明（frontmatter 仅 name/description）
├── README.md                                   # 本文件
├── LICENSE                                     # MIT
├── STATUS.md                                   # 项目状态、验证记录、待办
├── .gitignore
├── .wsproject                                  # 工作区卫生登记（keep_in_root: SKILL.md）
├── scripts/
│   └── motor_calc.py                           # 统一 CLI，6 个子命令，零第三方依赖
├── references/
│   ├── formulas.md                             # 公式、符号表、出处、适用条件与常见误用
│   └── efficiency_map_json_contract.md         # 效率 map JSON 稳定契约（v1）
├── tests/
│   └── test_motor_calc.py                      # 标准库 unittest（38 个用例）
└── output/                                     # 公开通用参数的示例输出（md/json/csv）
```

## 依赖与安装

- **Python 3.9+**（开发验证环境 Python 3.14.5），**仅用标准库**，无需安装任何第三方包；
- 可选安装到玻尔（Bohrium / 科学空间）本地客户端扫描目录 `~/.bohrium/skills/motor-design-calc/`：

```bash
mkdir -p ~/.bohrium/skills/motor-design-calc
cp -r SKILL.md scripts references "$HOME/.bohrium/skills/motor-design-calc/"
```

安装后重启客户端或开启下一轮会话以重新扫描/发现 Skill（当前对话不会自动重载）。
玻尔云端也以 `motor-design-calc` 名称发布了带 `scripts/`、`references/` 的 Skill（版本信息见 `STATUS.md`）。

Windows 下把下文命令中的 `python3` 换成 `py -3`。

## 快速开始

以下命令在 Skill 目录（仓库根）执行；脚本从自身目录解析依赖，不依赖当前工作目录。

### 1) 极槽配合与绕组核算

```bash
python3 scripts/motor_calc.py slot-pole-winding --slots 48 --poles 8 --speed-rpm 3000
python3 scripts/motor_calc.py slot-pole-winding --slots 12 --poles 10 --json
```

48 槽 8 极输出要点：q = 2（整数槽）、极距 6 槽、槽距角 30° 电角度、单元电机 t = 4（12 槽 2 极）、
kd1 = 0.9659、kp1 = 1、kw1 = 0.9659、齿谐波 11/13/23/25 次、齿槽转矩阶次 LCM(48, 8) = 48（每槽距 1 个周期）。
12 槽 10 极：q = 2/5 分数槽、kw1 = 0.9330（kp1 = 0.9659、kd1 = 0.9659）、齿槽阶次 60。

### 2) 电磁力波阶次速查

```bash
python3 scripts/motor_calc.py force-wave --slots 48 --poles 8 --speed-rpm 3000
python3 scripts/motor_calc.py force-wave --slots 48 --poles 8 --speed-rpm 3000 --mode-freqs "8:1200,16:1800" --json
```

48 槽 8 极（p=4，3000 rpm，f1=200 Hz）：定子谐波 μ=+4（kw 0.9659）与 −20（kw 0.2588），转子ν=4 →
力波 0 阶@0 Hz（均匀呼吸力）、8 阶@2f1=400 Hz、16 阶@400 Hz、24 阶@0 Hz（静态力）。
给定模态频率时按 `n_res = 60·f_mode / m_mech` 换算共振转速；**未给模态频率时只给阶次-频率关系并提示需模态试验/仿真**。

### 3) 转矩脉动与谐波注入估算

```bash
python3 scripts/motor_calc.py torque-ripple --slots 12 --poles 10 --speed-rpm 3000 \
  --emf-harmonics "5:2,7:1" --inject "5:1.5:-180,7:1.5:-180" --rated-torque-nm 20 --cogging-torque-nm 0.5
```

反电势 E5 = 2%、E7 = 1% → 6 次转矩脉动 3.0%（占平均转矩，1500 Hz = 6f1）；按理想注入（5/7 次各 1.5%、A 相相位 −180°）
可抑制约 100%（简化模型估算）。不提供 `--inject` 时工具会给出理想 5/7 次注入幅值/相位与残余脉动计算。
**输出已醒目标明「估算，不是有限元仿真」**。

### 4) 工况匹配与电驱动选型

```bash
# 整车工况
python3 scripts/motor_calc.py drive-matching --mass-kg 1800 --wheel-radius-m 0.32 --gear-ratio 9.5 \
  --speed-kmh 100 --grade-pct 5 --cd-a 0.65 --accel-mps2 1.0 \
  --motor-peak-torque-nm 300 --motor-continuous-torque-nm 120 --motor-max-speed-rpm 14000 \
  --motor-peak-power-kw 150 --motor-base-speed-rpm 4000 --max-speed-kmh 160 --gear-candidates "8,9.5,11,12"

# 直接工况（转速-转矩需求 + 电磁参数）
python3 scripts/motor_calc.py drive-matching --speed-rpm 3000 --torque-nm 100 \
  --poles 8 --flux-wb 0.08 --ld-h 0.0003 --lq-h 0.0006 --rs-ohm 0.03 --dc-bus-v 400 --current-limit-a 250 \
  --motor-max-speed-rpm 12000 --motor-peak-torque-nm 150
```

整车示例：100 km/h、5% 坡度、1 m/s² 加速（1800 kg、r=0.32 m、i=9.5、η=0.92）→ 总阻力约 3200 N、
电机需求约 7875 rpm / 117.2 N·m / 96.6 kW；给出超速/超扭/持续转矩/功率/弱磁区风险、速比可行区间与候选速比表。
直接示例（3000 rpm / 100 N·m）：V_max = 230.9 V、基速约 3903 rpm、电流极限 250 A 下 MTPA 最大转矩约 152.7 N·m，工作点可达。

### 5) 控制参数初值

```bash
python3 scripts/motor_calc.py control-init --pole-pairs 4 --rs-ohm 0.1 --ld-h 0.0005 --lq-h 0.0008 \
  --flux-wb 0.05 --dc-bus-v 300 --switching-freq-hz 10000 --rated-current-a 80 \
  --inertia-kgm2 0.01 --speed-rpm 3000
```

示例输出：电流环默认带宽 f_sw/20 = 500 Hz → Kp_d = 1.5708 V/A、Ki_d = 314.16 V/(A·s)、Kp_q = 2.5133 V/A、Ki_q = 314.16 V/(A·s)；
IPM 在 80 A 峰值下 MTPA β ≈ 20.94°（id ≈ −28.6 A、iq ≈ 74.7 A、T ≈ 26.26 N·m）；特征电流 100 A、基速约 5721 rpm；
3000 rpm 电压极限椭圆圆心 −100 A、半轴 275.7 A / 172.3 A。

### 6) 损耗与效率分布估算

```bash
python3 scripts/motor_calc.py loss-efficiency --pole-pairs 4 --rs-ohm 0.03 --ld-h 0.0003 --lq-h 0.0006 \
  --flux-wb 0.08 --speeds 1000,3000,6000 --torques 0,25,50,75 --dc-bus-v 400 --current-limit-a 250 \
  --iron-loss-w 300 --iron-loss-ref-rpm 3000 --friction-torque-nm 1 --stray-loss-pct 0.5 \
  --out-json efficiency_map.json --out-csv efficiency_map.csv --out-md efficiency_map.md
```

**输出已醒目标明「简化解析模型估算，不能替代实测效率 map 或有限元仿真」**。
效率网格 JSON 为稳定契约（`schema: motor-design-calc/efficiency-map/v1`），字段包括：
`metadata`、`inputs`、`units`、`speed_rpm[]`、`torque_nm[]`、`efficiency_pct[][]`、`feasible[][]`、
`phase_current_a[][]`、`current_angle_deg[][]`、`losses{copper_w, iron_w, mechanical_w, stray_w, input_w, output_w}`、
`limits`、`assumptions`、`warnings`、`not_evaluated`；网格统一 `[转速][转矩]`，零转矩/不可达点为 `null`。
完整字段、单位、空值与 CSV 表头见 [`references/efficiency_map_json_contract.md`](references/efficiency_map_json_contract.md)。

## 通用输出与退出码

- 默认：Markdown 表格到标准输出（含输入回显、单位、假设、未评估项、警告、免责声明）；
- `--json`：结构化 JSON 到标准输出；`--out-json PATH` / `--out-md PATH` / `--out-csv PATH`（仅 `loss-efficiency`）写文件；`--quiet` 抑制标准输出；
- 退出码：`0` 成功；`2` 输入参数缺失/非法（中文错误写到 stderr）；`1` 运行时错误；
- 电流口径：电磁/控制/损耗模块全部使用**相电流峰值（幅值）**，不是有效值；
- 参数缺失/非法示例：

```bash
python3 scripts/motor_calc.py slot-pole-winding --slots 47 --poles 8   # 退出码 2，中文错误
python3 scripts/motor_calc.py force-wave --slots 48 --poles 8           # 退出码 2，缺转速/频率
```

## 测试与自检

```bash
python3 -m unittest discover -s tests -v
```

标准库 unittest 覆盖 6 个子命令的正常算例（含手算校核：48s8p kw=0.9659、12s10p kw=0.9330、力波阶次与频率、
注入抑制、车辆阻力/需求转矩、PI 初值、MTPA/基速、效率网格维度与损耗一致性）、边界/非法输入、JSON 结构与退出码。
当前 38 个用例全部通过（约 0.4 s）。

## 输出示例

`output/` 目录保存了公开通用参数生成的样例：

| 文件前缀 | 子命令 |
|---|---|
| `example_slot_pole_winding_48s8p` / `_12s10p` | slot-pole-winding |
| `example_force_wave_48s8p` | force-wave |
| `example_torque_ripple_12s10p` | torque-ripple |
| `example_drive_matching_vehicle` / `_direct` | drive-matching |
| `example_control_init` | control-init |
| `example_loss_efficiency`（md/json/csv） | loss-efficiency |

## 限制与免责声明

- 所有计算为**简化解析模型估算**：不替代有限元电磁/结构/热仿真、样机台架测试、标准试验报告与最终选型决策；
- 分数槽分布系数按槽星图矢量合成，与部分教材"等效槽数"解析式可能略有差异，**以教材原式为准，使用前核对**；
- 力波只给阶次与频率关系，不计算幅值与结构响应；共振转速需锤击/激振模态试验或有限元模态分析给定模态频率；
- 转矩脉动/谐波注入为简化准静态模型，未计电感、饱和、逆变器电压余量与电流环带宽，注入相位需按实测反电势校正；
- 效率估算未计磁饱和、温度对磁链/电感影响、交流铜损、PWM 谐波附加铁损与热约束，默认参数仅作演示；
- 正式设计必须经过有限元仿真、样机实测、标准试验与设计评审确认。

## 许可

MIT，见 [`LICENSE`](LICENSE)。
