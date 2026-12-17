---
name: motor-design-calc
description: "电机设计与分析速算 Skill（纯公式估算，6 个子命令）：极槽配合与绕组核算（q、极距、槽距角、单元电机、绕组系数、谐波、齿槽转矩阶次）、径向电磁力波阶次与频率速查、转矩脉动阶次与 5/7 次谐波电流注入估算、电机外特性与工况匹配选型（整车/负载工况、基速、弱磁、传动比匹配）、控制参数初值（电流环/速度环 PI、MTPA、电压极限椭圆、弱磁边界）、损耗与效率分布估算（转速-转矩网格，输出 Markdown/CSV/JSON）。当用户说“算一下极槽配合/每极每相槽数 q/绕组系数”“12槽10极齿槽转矩阶次”“电磁力波阶次和频率”“5次7次谐波注入抑制转矩脉动”“100km/h爬坡要多大电机转矩/减速比怎么选”“电流环速度环 PI 初值/MTPA角是多少/弱磁边界”“估一下效率 map/铜损铁损效率分布”，或给出电机极槽/电感/磁链/工况参数要求快速估算时使用。非触发边界：不替代有限元电磁/结构/热仿真、样机台架测试与标准试验报告，不做最终选型决策确认，不做控制器硬件/电路设计，不做多物理场耦合或控制代码生成，也不处理与电机设计计算无关的泛化问答；参数不足时先列出缺项而不是编造数值。"
---

# 电机设计与分析速算（motor-design-calc）

## 目标

把电机设计/分析中的常用公式变成**可重复、可溯源、带单位**的命令行速算：
6 个子命令都走统一入口 `scripts/motor_calc.py`（纯 Python 3 标准库，零第三方依赖），
默认输出 Markdown 表格，`--json` 输出结构化 JSON，可同时 `--out-md` / `--out-json` / `--out-csv` 写文件。

**硬性原则：所有数值只能来自脚本输出，不得在回答中编造或改写脚本没有输出的数字；参数不足时列出缺项，不硬下结论。所有结果都是简化解析模型估算，必须向用户转述其假设、未评估项与免责声明。**

## 何时使用 / 非触发边界

使用场景：

- 极槽配合与绕组核算：q、极距、槽距角、单元电机、分布/短距/绕组系数、谐波绕组系数、齿谐波、齿槽转矩阶次；
- 径向电磁力波阶次与频率速查，及在给定模态频率时的共振转速换算；
- 转矩脉动阶次与 5/7 次谐波电流注入抑制估算；
- 整车/负载工况到电机转速-转矩-功率需求、基速/弱磁区间、减速比匹配、超速/超扭风险提示；
- PMSM 电流环/速度环 PI 初值、MTPA 角、电压极限椭圆、弱磁边界；
- 转速-转矩网格的效率分布估算（Markdown/CSV/JSON，JSON 契约见 `references/efficiency_map_json_contract.md`）。

不要用于：

- 替代有限元电磁/结构/热仿真、样机台架测试、标准试验报告或最终选型决策确认；
- 控制器硬件/电路设计、逆变器拓扑与器件选型、控制代码生成；
- 多物理场耦合仿真、磁路/热网络详细建模、加工工艺设计；
- 与电机设计计算无关的泛化问答（此时不应触发本 Skill）。

## 通用约定

- 本目录相对路径执行（脚本从自身目录解析，不依赖当前工作目录）：
  ```bash
  python3 scripts/motor_calc.py --help
  ```
  Windows 下把 `python3` 换成 `py -3`。
- 所有子命令都支持：`--json`（JSON 到标准输出）、`--out-json PATH`、`--out-md PATH`、`--quiet`（不打印 Markdown）；
  `loss-efficiency` 另有 `--out-csv PATH`。默认输出 Markdown（带输入回显、单位、假设、警告、未评估项、免责声明）。
- **退出码约定**：`0` 成功；`2` 输入参数缺失/非法（中文错误写到 stderr，含 `输入错误：` 或 `参数错误：` 前缀）；`1` 运行时错误。
- 电流口径：所有电磁/控制/损耗模块的电流均为**相电流峰值（幅值）**，不是有效值。
- 每个 JSON 均含 `schema`、`tool`、`version`、`command`、`disclaimer`、`metadata`、`inputs`、`assumptions`、`warnings`、`not_evaluated`；
  公式、符号表、适用条件与常见误用见 `references/formulas.md`。

## 工作流（按顺序执行）

1. **识别子命令与输入完整性**：先判断用户问题属于 6 个子命令中的哪个（或多个），列出缺失参数；参数不足时直接运行脚本看中文报错或结构化 `warnings`/`not_evaluated`，把缺项原样告诉用户，不要自行编造极槽、电感、磁链、工况等数值。
2. **运行对应子命令**（命令见下），默认 Markdown 给用户看；需要后续处理/绘图时加 `--json` 或 `--out-json`。
3. **转述结果与边界**：引用数值必须来自脚本输出，注明单位；同时转述该子命令的假设、警告、未评估项与免责声明；涉及共振/选型/效率 map 时要明确说明需模态试验、FEA、台架或实测确认。
4. **多步串联时的建议顺序**：
   - 极槽/绕组（`slot-pole-winding`）→ 力波阶次（`force-wave`）→ 转矩脉动/注入（`torque-ripple`）→ 控制初值（`control-init`）→ 损耗效率（`loss-efficiency`）；
   - 选型匹配：`drive-matching` 整车工况给出转速/转矩需求与速比区间，再用 `drive-matching` 直接模式（或 `control-init`/`loss-efficiency`）做电参数校核。
5. **参数含糊时**：例如"估一下效率"但没给电阻/磁链/铁损基准——先用脚本默认行为（缺铁损/机械损会警告）或要求用户补关键参数；不要静默假设后当结论。

## 6 个子命令

以下命令均在 Skill 目录下执行；Windows 将 `python3` 换成 `py -3`。

### 1) slot-pole-winding — 极槽配合与绕组核算

```bash
python3 scripts/motor_calc.py slot-pole-winding --slots 48 --poles 8 --out-md out.md --out-json out.json
python3 scripts/motor_calc.py slot-pole-winding --slots 12 --poles 10 --layers 2 --pitch 1 --json
python3 scripts/motor_calc.py slot-pole-winding --slots 48 --poles 8 --speed-rpm 3000 --json
```

- 输入：`--slots Q`（必填，≥2）、`--poles 2p`（必填，偶数）、`--phases m`（默认 3）、`--layers`（1 或 2，默认 2）、
  `--pitch y`（槽，默认 floor(Q/(2p))）、`--max-harmonic`（默认 25）、`--speed-rpm`（可选，算齿槽频率）。
- 校验：`Q` 必须能被 `m` 整除，否则退出码 2。
- 输出：q（分数形式 b+c/d 与整数/分数槽判定）、极距 τ、槽距角 α、单元电机 t = gcd(Q,p)、
  基波 kd/kp/kw、逐次奇次谐波绕组系数、齿谐波次数（整数槽 ν = k·Q/p ± 1）、
  齿槽转矩基波阶次 LCM(Q,2p)、每槽距周期数、可选齿槽频率。
- 关注点：分数槽分布系数按槽星图矢量合成（kd=kw/kp），与教材"等效槽数"式可能略有差异（见 references/formulas.md）；
  单层绕组按等效双层星图近似并提示；齿槽阶次不含斜槽/极弧削弱系数。

### 2) force-wave — 径向电磁力波阶次速查

```bash
python3 scripts/motor_calc.py force-wave --slots 48 --poles 8 --speed-rpm 3000
python3 scripts/motor_calc.py force-wave --slots 48 --poles 8 --speed-rpm 3000 --mode-freqs "8:1200,16:1800" --json
python3 scripts/motor_calc.py force-wave --slots 12 --poles 10 --f1-hz 250 --stator-orders "5,-7" --rotor-orders "5" --json
```

- 输入：`--slots`、`--poles`（必填）；`--speed-rpm` 或 `--f1-hz`（至少一个，用于频率换算到 Hz）；
  可选 `--stator-orders`（带符号极对数阶次，逗号分隔，正=正向/负=反向；省略则由绕组星图推导）、
  `--rotor-orders`（默认仅永磁基波 p）、`--order-limit`（默认 24）、`--max-stator-harmonics`（默认 8）、
  `--kw-threshold`（默认 0.02）、`--mode-freqs`（`阶次:模态频率Hz,...`）。
- 输出：定子空间谐波表（带符号阶次、绕组系数/相对幅值、转向）、转子谐波表、力波表
  （定子 μ、转子 ν、关系、力波阶次 |μ±ν|、频率系数 ×f1、频率 Hz、机械阶次）、
  `--mode-freqs` 给定时的共振转速候选表。
- 关注点：力波阶次是**空间极对数（模态阶数）**，机械阶次 m_mech = p·f_factor 才是每机械转周期数；
  未给模态频率时**只给阶次与频率关系**并提示需锤击/激振模态试验或有限元模态分析，不猜共振转速。

### 3) torque-ripple — 转矩脉动阶次与谐波注入估算

```bash
python3 scripts/motor_calc.py torque-ripple --slots 12 --poles 10 --speed-rpm 3000 \
  --emf-harmonics "5:2,7:1" --inject "5:1.5:-180,7:1.5:-180" --rated-torque-nm 20 --cogging-torque-nm 0.5
```

- 输入：`--slots`、`--poles`（必填，用于齿槽阶次）；可选 `--speed-rpm` 或 `--f1-hz`；`--rated-torque-nm`、`--cogging-torque-nm`（峰峰值，N·m）；
  `--emf-harmonics "阶次:幅值%[:相位deg],..."`（相对基波百分比）；`--inject "阶次:幅值%[:相位deg],..."`（相对基波电流百分比）。
- 输出：注入前/后 6k 次转矩脉动占平均转矩百分比、主导阶次抑制率、**理想 5/7 次注入参数**（幅值%与相位°、残余脉动、抑制率）、
  反电势谐波对应的转矩脉动电阶次/机械阶次/频率、齿槽转矩阶次与占额定转矩百分比。
- **必须醒目标明「估算，不是有限元仿真」**（输出中已内置）；假设：准静态三相功率模型，忽略电感/饱和/电压余量/电流环带宽，注入相位按 A 相 `I_h·cos(hθ+φ)`；
  不做相位校正直接照抄幅值可能反而增大脉动。

### 4) drive-matching — 电机外特性与工况匹配选型

```bash
# 整车工况：求需求转速/转矩/功率、裕度风险、速比区间与候选速比
python3 scripts/motor_calc.py drive-matching --mass-kg 1800 --wheel-radius-m 0.32 --gear-ratio 9.5 \
  --speed-kmh 100 --grade-pct 5 --cd-a 0.65 --accel-mps2 1.0 \
  --motor-peak-torque-nm 300 --motor-continuous-torque-nm 120 --motor-max-speed-rpm 14000 \
  --motor-peak-power-kw 150 --motor-base-speed-rpm 4000 --max-speed-kmh 160 --gear-candidates "8,9.5,11,12"

# 直接工况：给定转速-转矩需求 + 电磁参数，算基速/弱磁/电压极限与可达性
python3 scripts/motor_calc.py drive-matching --speed-rpm 3000 --torque-nm 100 \
  --poles 8 --flux-wb 0.08 --ld-h 0.0003 --lq-h 0.0006 --rs-ohm 0.03 --dc-bus-v 400 --current-limit-a 250 \
  --motor-max-speed-rpm 12000 --motor-peak-torque-nm 150 --json
```

- 模式：`--mode auto|vehicle|direct`（默认 auto）。
- 整车输入：`--mass-kg`、`--wheel-radius-m`、`--gear-ratio`、`--speed-kmh`（必填）；可选 `--grade-pct` 或 `--grade-deg`、
  `--crr`（默认 0.012）、`--cd-a`（未给按 0 并警告）、`--rho`（默认 1.225）、`--drivetrain-eff`（默认 0.92）、
  `--accel-mps2`、`--max-speed-kmh`、`--gear-candidates`。
- 电机限值/电参数（均可选）：`--motor-peak-torque-nm`、`--motor-continuous-torque-nm`、`--motor-max-speed-rpm`、
  `--motor-peak-power-kw`、`--motor-base-speed-rpm`、`--poles/--pole-pairs`、`--flux-wb`、`--ld-h`、`--lq-h`、`--rs-ohm`、`--dc-bus-v`、`--current-limit-a`。
- 输出：行驶阻力分项、车轮/电机需求转速-转矩-功率；裕度校核（超扭/持续转矩不足/超速/功率不足/弱磁区）；
  传动比可行区间（峰值转矩下界、最高转速上界）、候选速比表、当前速比理论最高车速；直接模式还可输出 MTPA 电流极限点、
  基速、空载基速、特征电流、电流极限下最高转速估算、当前工作点 id/iq/可行性。
- 关注点：未给 `--cd-a` 会低估高速需求；坡度百分比按 tanα×100；仅电动工况；V_max=V_dc/√3 未计调制余量。

### 5) control-init — 控制参数初值

```bash
python3 scripts/motor_calc.py control-init --pole-pairs 4 --rs-ohm 0.1 --ld-h 0.0005 --lq-h 0.0008 \
  --flux-wb 0.05 --dc-bus-v 300 --switching-freq-hz 10000 --rated-current-a 80 \
  --inertia-kgm2 0.01 --speed-rpm 3000 --json
```

- 必填：`--pole-pairs` 或 `--poles`、`--rs-ohm`、`--ld-h`、`--lq-h`、`--flux-wb`、`--dc-bus-v`、`--switching-freq-hz`。
- 可选：`--current-bw-hz`（默认 f_sw/20）、`--speed-bw-hz`（给惯量时默认电流环/10）、`--inertia-kgm2`、`--viscous-nms`、
  `--damping-ratio`（默认 1.0）、`--rated-current-a`、`--torque-nm`、`--speed-rpm`。
- 输出：电流环 d/q 轴 PI（`Kp = ω_c·L`、`Ki = ω_c·R_s`、离散项、Ti、电压限幅）；速度环 PI（`Kp=(2ζJω_s−B)/Kt`、`Ki=Jω_s²/Kt`、`Kt`）；MTPA（β、id/iq、转矩、T/I，SPM β≈0 与 IPM β>0 区分）；电压极限椭圆（圆心 −ψf/Ld、半轴 V_max/(ωLd)、V_max/(ωLq)）；
  基速、空载基速、特征电流 I_ch、电流极限下最高转速与弱磁区判定；指定转速下电流/电压极限内最大转矩估算。
- 关注点：PI 形式 `u = Kp·e + Ki·∫e dt`；带宽需留数字延迟裕度；V_max = V_dc/√3；电压椭圆用 R=0 近似而基速含 R；未给惯量时不算速度环。

### 6) loss-efficiency — 损耗与效率分布估算

```bash
python3 scripts/motor_calc.py loss-efficiency --pole-pairs 4 --rs-ohm 0.03 --ld-h 0.0003 --lq-h 0.0006 \
  --flux-wb 0.08 --speeds 1000,3000,6000 --torques 0,25,50,75 --dc-bus-v 400 --current-limit-a 250 \
  --iron-loss-w 300 --iron-loss-ref-rpm 3000 --friction-torque-nm 1 --stray-loss-pct 0.5 \
  --out-json efficiency_map.json --out-csv efficiency_map.csv --out-md efficiency_map.md
```

- 必填：`--pole-pairs/--poles`、`--rs-ohm`、`--ld-h`、`--lq-h`、`--flux-wb`、`--speeds`、`--torques`
  （网格支持逗号列表或 `起:止:步长`，单轴 ≤500 点）。
- 可选：`--dc-bus-v`、`--current-limit-a`、`--temp-c`、`--ref-temp-c`、`--alpha-cu`、
  `--iron-loss-w` + `--iron-loss-ref-rpm`（必须成对出现）、`--iron-loss-eddy-fraction`、`--iron-loss-hyst-exponent`、
  `--friction-torque-nm`、`--windage-coeff`、`--stray-loss-pct`。
- 输出：Markdown 效率表与损耗明细；CSV 逐点明细；JSON 契约（`schema: motor-design-calc/efficiency-map/v1`）：
  `metadata` / `inputs` / `units` / `speed_rpm[]` / `torque_nm[]` / `efficiency_pct[][]` / `feasible[][]` /
  `phase_current_a[][]` / `current_angle_deg[][]` / `losses{copper_w, iron_w, mechanical_w, stray_w, input_w, output_w}` /
  `limits` / `assumptions` / `warnings` / `not_evaluated`，网格一律 `[转速][转矩]`。完整字段与空值约定见
  `references/efficiency_map_json_contract.md`。
- **必须醒目标明「简化解析模型估算，不能替代实测效率 map 或有限元仿真」**（输出已内置）。
- 零转矩点效率为 `null`（不适用），不可达点为 `null` 且 `feasible=false`；未给 V_dc/Imax/铁损基准会警告并说明结果偏乐观。

## 公式、假设与参考文献

- 各子命令公式、符号表、适用条件、简化假设与常见误用：`references/formulas.md`；
- 效率 map JSON 契约（字段、单位、网格结构、空值约定、CSV 表头）：`references/efficiency_map_json_contract.md`；
- 示例输出（公开通用参数）：仓库 `output/` 目录；
- 所有公式出处为按主题列出的教材/手册/IEEE 文献，具体符号与近似约定**以教材原式为准，使用前核对**。

## 自检与测试

```bash
python3 -m unittest discover -s tests -v
```

测试覆盖（标准库 unittest，不依赖第三方包）：

- `slot-pole-winding`：48 槽 8 极 q=2、kd=kw=0.9659、单元电机 12 槽 2 极、齿槽阶次 48；12 槽 10 极 q=2/5、kw=0.9330、齿槽阶次 60；
  9 槽 8 极 kw=0.9452；非法槽数/极数退出码 2；
- `force-wave`：48 槽 8 极 → 基波相互作用 0 阶@0 Hz 与 8 阶@2f1，5 次空间谐波（−20 阶）参与产生 16 阶@2f1 与 24 阶@0 Hz；
  `--mode-freqs` 共振转速换算；缺转速/频率退出码 2；
- `torque-ripple`：E5=2%、E7=1% → 6 次脉动 3.0%；按理想注入（5/7 各 1.5%、相位 −180°）抑制后残差 ≈ 0；齿槽阶次 60 与占额定转矩百分比；
  非对称/偶数谐波输入退出码 2；
- `drive-matching`：整车工况阻力/转速/转矩手算校核、超速/超扭警告、速比区间与候选速比；直接工况基速/弱磁/可达性；非法/缺参退出码 2；
- `control-init`：典型参数下 d/q 电流环 Kp/Ki 手算值（如 L=0.5 mH、Rs=0.1 Ω、f_bw=500 Hz → Kp=1.5708 V/A、Ki=314.16 V/(A·s)）、
  速度环公式、SPM β=0 / IPM β>0、基速与电压椭圆；缺参退出码 2；
- `loss-efficiency`：效率网格维度与 `[speed][torque]` 语义、零转矩 `null`、不可达点 `feasible=false`、JSON 契约字段与 CSV 表头；
  温度修正与铁损缩放手算校核；缺参/非法网格退出码 2；
- 全部子命令：`--json` 输出必须为合法 JSON 且含 `schema/disclaimer/warnings/assumptions/not_evaluated`，`--out-md/--out-json` 写文件成功。

## 依赖与平台

- Python 3.9+（开发验证环境 Python 3.14.5）；**仅用 Python 标准库，零第三方依赖**（不需要 numpy/matplotlib）。
- 脚本路径相对自身目录解析，不依赖当前工作目录；输入/输出文件显式传路径，失败返回非 0。
- 在 Windows 上可用 `py -3` 代替 `python3`；入口已把 stdout/stderr 设为 UTF-8。
- 仅作为工程估算与教学/科研辅助工具；正式设计必须经有限元仿真、样机试验与设计评审确认。
