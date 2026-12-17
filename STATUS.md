# STATUS — motor-design-calc

## 目标

开发并发布「电机设计与分析速算」Skill（规范名 `motor-design-calc`）：面向电机 / 电驱动设计的纯公式估算工具包，
一个 Skill 内包含 6 个子命令（极槽配合与绕组核算、电磁力波阶次速查、转矩脉动与谐波注入估算、外特性与工况匹配选型、
控制参数初值、损耗与效率分布估算），纯 Python 3 标准库零依赖；同时作为公开 GitHub 作品、本机玻尔技能与玻尔云端公开 Skill 交付。

## 当前状态

**已完成（本地验证 + 已推送 GitHub 公开仓库 + 已安装本机玻尔技能目录并读回 sha256 + 玻尔云端已发布 1.0.0 且设为 public）**。

- 工作副本：`projects/01-agent-tooling/motor-design-calc`
- 公开仓库：<https://github.com/shen1950/motor-design-calc>（public，默认分支 `main`）
- 远端：`origin = git@github.com:shen1950/motor-design-calc.git`
- 初始提交：`e7f0195`（`feat: add motor-design-calc skill with six motor design calculators`）；本 `STATUS.md` 与发布回执在后续提交入库
- 本机安装：`<user-home>/.bohrium/skills/motor-design-calc/`（仅 `SKILL.md`、`scripts/motor_calc.py`、`references/formulas.md`、
  `references/efficiency_map_json_contract.md`；读回 sha256 与工作副本一致；`~/.bohrium` 经检测为真实目录非 Junction，仅新建本 Skill 子目录，未改动其他 Skill）
- 玻尔云端：skill id **2582**，名称 `motor-design-calc`，版本 `1.0.0`，versionId `skillver__rqLb1huc5FXWgPCn8oOZ25r`，
  draft revision 1，发布时间 `2026-12-17T18:38:30.096Z`；publish-check `publishable=true`、5 项检查全 passed、
  checksum `efa49f36475a82f32b09dfe5460bf0fd8f987601649b97d632bc4678e151d575`；先 `visibility private` 后
  `visibility public` 成功（回执见 `output/cloud_publish_receipt.json` / `.md`）；`scixVisible=false`（科学空间展示开关，待用户确认是否需网页端开启）

## 完成内容

- `SKILL.md`：frontmatter 仅 `name: motor-design-calc` 与单行 `description`（触发场景 + 非触发边界）；正文含 6 个子命令可复制命令、
  输入/输出、工作流、假设与免责声明、自检命令；正文约 190 行（<500）。
- `scripts/motor_calc.py`：统一 CLI（`python3 scripts/motor_calc.py <子命令>`），6 个子命令，纯标准库（argparse/csv/io/json/math/fractions 等），
  每个子命令支持 `--json`、`--out-json`、`--out-md`（`loss-efficiency` 另有 `--out-csv`）与 `--quiet`；默认 Markdown 输出；
  退出码 0/2/1（2=输入缺失/非法，中文错误）；所有输出含输入回显、单位、假设、警告、未评估项与免责声明。
  - `slot-pole-winding`：q（整数/分数槽及分母）、极距、槽距角、单元电机 t=gcd(Q,p)、槽星图分布/短距/绕组系数、
    奇次谐波绕组系数表、齿谐波（整数槽 ν=k·Q/p±1）、齿槽转矩阶次 LCM(Q,2p) 与每槽距周期，可选齿槽频率。
  - `force-wave`：绕组星图推导定子空间谐波（带符号极对数阶次、转向、kw），转子谐波 f_r=(ν/p)f1，力波表（|μ±ν|、频率系数/Hz、机械阶次、0 阶呼吸/静态力/1 阶提示），
    `--mode-freqs` 给定模态频率时按 n_res=60·f_mode/m_mech 换算共振转速；未给时只给阶次-频率关系并提示需模态试验/FEM。
  - `torque-ripple`：三相对称准静态时域模型（720 点/周期）计算 6k 次转矩脉动（注入前/后 % 平均转矩）、抑制率、
    理想 5/7 次注入（复相量线性最小范数求解，给出幅值%与相位°）、反电势谐波对应阶次、齿槽阶次与占额定转矩百分比；
    JSON/Markdown 醒目标明「估算，不是有限元仿真」。
  - `drive-matching`：整车工况（滚动/坡度/风阻/加速阻力、电机需求转速/转矩/功率、超扭/持续转矩/超速/功率/弱磁风险、
    速比可行区间、候选速比表、最高车速校核）与直接工况（MTPA 电流极限点、基速/空载基速/特征电流、弱磁区判定、
    电压极限下工作点可达性、电流角、端电压）；未给 `--cd-a` 按 0 并警告。
  - `control-init`：电流环 d/q 轴 PI（Kp=ω_c·L、Ki=ω_c·R、离散项、Ti、电压限幅）、速度环 PI（Kp=(2ζJω_s−B)/Kt、Ki=Jω_s²/Kt）、
    MTPA（SPM β≈0 / IPM β>0，T=1.5p[ψf iq+(Ld−Lq)id iq]）、电压极限椭圆（圆心 −ψf/Ld、半轴 V_max/(ωLd)、V_max/(ωLq)）、
    基速（含 R）、空载基速、特征电流、电流极限下最高转速、指定转速最大转矩估算。
  - `loss-efficiency`：转速-转矩网格（列表或 起:止:步长），MTPA/弱磁工作点数值求解，铜损（温度修正）、两项基准缩放铁损、
    机械损、杂散损，输出 Markdown 表 + CSV 明细 + 稳定 JSON 契约（`motor-design-calc/efficiency-map/v1`），
    零转矩/不可达点为 `null`，不可达点 `feasible=false` 并警告。
- `references/formulas.md`：6 个子命令的公式、符号表、出处（教材/手册/IEEE 文献按主题标注，明确「以教材原式为准，使用前核对」）、
  适用条件、简化假设与常见误用。
- `references/efficiency_map_json_contract.md`：效率 map JSON 稳定契约（顶层字段、metadata、inputs、units、二维网格 `[转速][转矩]` 语义、
  losses、limits、空值约定、最小示例、CSV 表头、消费端热力图建议）。
- `README.md`（中文）、`LICENSE`（MIT）、`.gitignore`、`.wsproject`（`keep_in_root: ["SKILL.md"]`）。
- `tests/test_motor_calc.py`：38 个标准库 unittest 用例（见下）。
- `output/`：6 个子命令的公开通用参数样例（`example_slot_pole_winding_48s8p` / `_12s10p`、`example_force_wave_48s8p`、
  `example_torque_ripple_12s10p`、`example_drive_matching_vehicle` / `_direct`、`example_control_init`、
  `example_loss_efficiency`（md/json/csv））与发布回执 `cloud_publish_receipt.json` / `.md`。
- `_scratch/2026-12-18/`：一次性脚本（`create_github_repo.py`）、云端暂存目录/ ZIP（`cloud-stage/motor-design-calc.zip`）、
  lint 报告存档（`lint-reports/`）、玻尔接口回执原始 JSON（`bohrium/`）。

## 验证结果

1. **单元测试（工作副本）**：`py -3 -m unittest discover -s tests -v` → **38 tests OK**（约 0.35 s）。覆盖：
   - 48 槽 8 极：q=2 整数槽、kd=kw=0.965926、kp=1、t=4、单元电机 12 槽 2 极、齿槽阶次 48（每槽距 1）、齿谐波 11/13/23/25 次 kw≈0.9659、5/7 次 kw≈0.2588；
   - 12 槽 10 极：q=0+2/5 分数槽、kw=0.933013（kp=0.965926、kd=0.965926）、齿槽阶次 60（每槽距 5）；9 槽 8 极 kw=0.945214；
   - 短距 y=5：kp=sin(75°)=0.9659、kw=kd·kp；齿槽频率 48·3000/60=2400 Hz；
   - force-wave 48s8p 3000 rpm（f1=200 Hz）：定子 μ=+4(kw 0.9659)、−20(kw 0.2588)，力波 0 阶@0、8 阶@400 Hz、16 阶@400 Hz、24 阶@0；机械阶次正确；
     `--mode-freqs 8:1200,16:1800` → 共振转速 9000 rpm / 13500 rpm；12s10p 谐波 5/−7 与 f1=250 Hz 时频率仅 0/500 Hz；显式 `--stator-orders/--rotor-orders` 生效；
   - torque-ripple：E5=2%、E7=1% → 6 次脉动 3.0%（1500 Hz、机械阶次 30）；理想注入 5/7 各 1.5%、相位 −180° → 残余 <0.05%、抑制率 >99%；
     相位错误（0°）时抑制率为负（脉动增大）；齿槽阶次 60、3000 Hz、0.5 N·m 峰峰值 / 20 N·m = 1.25%；
   - drive-matching：整车工况阻力/需求转速-转矩-功率与独立手算一致（7874.85 rpm / 117.17 N·m / 96.63 kW）；
     超扭/持续转矩不足/超速/功率不足警告触发；速比区间 3.7104..16.8892、160 km/h 下 i_max=10.5558、候选速比 20 触发超速；
     直接工况 3000 rpm/100 N·m 可达（恒转矩区、MTPA β=29.28°、电流极限 250 A 最大转矩 152.66 N·m、基速 3903.36 rpm、V_max=230.94 V、I_ch=266.67 A）；
     `--power-kw 30` → 95.49 N·m；13000 rpm/100 N·m/300 V 触发超速与工作点不可达；
   - control-init：L=0.5 mH、Rs=0.1 Ω、f_bw=500 Hz → Kp_d=1.570796 V/A、Ki_d=314.159 V/(A·s)、Kp_q=2.513274 V/A；Td=5 ms、Tq=8 ms；
     速度环（J=0.01、f_bw,s=50 Hz、Kt=0.328252）Kp=19.1414、Ki=3006.72；IPM 80 A → β=20.94°、id=−28.59 A、iq=74.72 A、T=26.26 N·m（独立公式复算一致）；
     SPM Ld=Lq → β=0；基速 5720.94 rpm、空载基速 8269.93 rpm、I_ch=100 A、I_max=80 A → 最高转速估算 41305.54 rpm；
     3000 rpm 椭圆圆心 −100 A、半轴 275.66 A / 172.29 A、MTPA 点在椭圆内；带宽 >f_sw/4 与 >f_sw/10 警告；
   - loss-efficiency：3×4 网格与契约字段齐全、形状一致；零转矩效率 null / feasible true / 输出 0；3000 rpm/25 N·m 手算一致
     （P_cu=1.5·R·I_peak²、P_out=7853.98 W、P_mech=314.16 W、P_stray=0.5%·P_out、P_in=各项之和、η=92.83%）；
     3000 rpm 零转矩铁损=300 W 基准；100 ℃ 温度修正 R=0.039432 Ω 且铜损上升；电流极限 100 A 时 100 N·m 不可达（feasible false、infeasible_points=1）；
     `起:止:步长` 网格解析；`--out-md/--out-json/--out-csv` 与 CSV 表头、零转矩留空；
   - 所有子命令：非法/缺失参数退出码 2 且 stderr 中文（`输入错误：` / `参数错误：`）、`--json` 为合法 JSON 且含公共字段、`--help`/`--version` 退出 0；
     未给必要参数时的缺项提示与警告均覆盖。
2. **Skill 体检（scix-skill-lint）**：
   - 项目目录：`py -3 projects/01-agent-tooling/scix-skill-lint/scripts/skill_lint.py projects/01-agent-tooling/motor-design-calc`
     → **error 0 / warn 2 / info 1**（PASS）；2 个 warn 均为 `CLOUD003`（`output/`、`_scratch/` 属本地产出/草稿目录，
     按规则不上云；`__pycache__` 已清），info 为 `TEST001`；脚本编译与 `--help` 均 ok（报告存档 `_scratch/2026-12-18/lint-reports/lint-project/`）。
   - 干净上云暂存包（`_scratch/2026-12-18/cloud-stage/motor-design-calc/`，仅 SKILL.md/README.md/LICENSE/scripts/references/tests）：
     `skill_lint.py <stage> --run-tests` → **error 0 / warn 0 / info 1**（PASS，info=TEST001），`--run-tests` 通过
     （报告存档 `_scratch/2026-12-18/lint-reports/lint-cloud-stage/`）；ZIP `motor-design-calc.zip` 83,184 字节，
     sha256 `fe9ff868ad018fefabed67fd3f19fdeed8c1b494fbea86720e3a62029eb8b4af`（≤20 MiB）。
3. **本机安装与读回校验**：复制到 `<user-home>/.bohrium/skills/motor-design-calc/` 后读回 sha256：
   SKILL.md `0a1afabf56a540d5340b8453f74584c9f236abaf42f05db1b9c4f986b7b7e1fb`（17443 B）、
   scripts/motor_calc.py `3eab7b341f69db9784ea2f26d85b4994387addfb2bea79aff9911638d48a5b04`（164796 B）、
   references/formulas.md `e2a9360fdc7c79835b6e9f2fba94df8bf383b82759209c4e1ecff82dbdb298d7`（25702 B）、
   references/efficiency_map_json_contract.md `3dc50f1730c37b7dcc07ece4245f347b6ecef2d7adee8fdbfcac75d10ce6efdf`（9716 B），均与工作副本一致；
   在安装目录跑 `slot-pole-winding --slots 48 --poles 8 --json` 成功（kw1=0.965926）。
4. **GitHub**：API 创建公开仓库 `shen1950/motor-design-calc` 返回 201（private=false，default_branch=main）；`git push -u origin main` 成功；
   `git ls-remote origin` 与 GitHub API 复核 `private=False`、`default_branch=main`、pushed_at `2026-12-17T18:38:02Z`。
5. **玻尔云端发布（ZIP 链路）**：查重（`skills search` motor-design-calc / motor design / 电机设计 与 768 项 `skills list` 名称扫描）无同名冲突 →
   `preflight`（stagingId `be3a6c4d-6b29-4d28-ad4a-7351494de746`，conflict null）→ `commit --action create --yes`（id 2582，draftRevision 1）→
   `draft get 2582`（revision 1，manifest name/version 正确）→ `draft publish-check 2582 --expected-revision 1`（publishable=true，5 项全 passed，issues []）→
   `draft publish 2582 --expected-revision 1`（versionId `skillver__rqLb1huc5FXWgPCn8oOZ25r`，label 1.0.0）→ `visibility private` 成功 →
   `visibility public` 成功（data.visibility=public）→ `detail`/`versions list` 复核 currentPublishedVersionId 与版本 1.0.0，`scixVisible=false`。
6. **工作区卫生门禁**：`py -3 tools/workspace-hygiene/wsweep.py sweep --project projects/01-agent-tooling/motor-design-calc --apply`
   后 `check` 退出码 0（`.wsbaseline.json` 入库）。

## 已知坑

- **`SKILL.md` 必须在项目根**（玻尔按技能根目录读取），但 wsweep 默认会把根目录非白名单文档收进 `output/`；已在 `.wsproject`
  登记 `keep_in_root: ["SKILL.md"]`，不要删掉该登记或搬走 SKILL.md。
- **体检 CLOUD003 是目录级提示**：项目目录含 `output/`、`_scratch/`（及 git 后可能 `.git/`）会被提示为不应上云；上云包必须在
  `_scratch/.../cloud-stage/` 重新暂存并剔除 `.git`、`output`、`_scratch`、`__pycache__`，再对暂存目录 lint（0 warn）。
- **`~/.bohrium` 是真实目录不是 Junction**：只允许新增/更新 `skills/motor-design-calc/`，不要删、重建或当作缓存清理，也不要动其他 Skill。
- **安装副本是快照**：工作副本才是源；后续修改后要重新复制并读回 sha256，不要只改安装副本。
- **分数槽分布系数**按槽星图矢量合成（kd=kw/kp），与部分教材"等效槽数"解析式可能略有差异；公式文档已注明以教材原式为准、使用前核对。
- **转矩脉动理想注入相位**依赖 A 相 `I_h·cos(hθ+φ)` 约定；示例中 E5=2%、E7=1% 时理想注入相位为 −180°（幅值各 1.5%）。
  只注入幅值不对相位会反而增大脉动（测试已锁定）。
- **效率网格零转矩点为 `null`**（效率不适用），不可达点为 `null` 且 `feasible=false`；消费端（热力图组件）不得把 `null` 当 0%。
- **电压极限口径**：V_max=V_dc/√3（SVPWM 线性调制区相电压峰值，未计调制比余量/死区/管压降）；电压极限椭圆展示用 R=0 近似，基速计算含 R。
- **电流口径**：全部模块 id/iq/I/Imax 均为相电流**峰值**；铜损 P_cu=1.5·R·(id²+iq²)=3·I_rms²·R。
- **参数成对约束**：`--iron-loss-w` 与 `--iron-loss-ref-rpm` 必须成对出现；`--poles` 与 `--pole-pairs` 同时给时必须满足 2p 一致。
- **Git 提交身份**：本机全局 `user.name` 为空，提交用 `git -c user.name="shen1950" -c user.email="$(git config user.email)" commit ...`，未修改 git 配置。
- **本地绝对路径不入库**：项目内文档/脚本/示例均未写本机绝对路径、个人姓名或邮箱；lint 原始报告含绝对路径，故只放 `_scratch` 不上云不入库。

## 下一步 / 待用户事项

1. **重启玻尔客户端或开启下一轮会话**，确认本机安装的 `motor-design-calc` 被自动发现并可触发（本轮仅完成安装与读回校验，未验证客户端重新扫描）。
2. **云端 `scixVisible=false`**：`visibility=public` 已生效，但科学空间 Skills 展示开关为 false；如希望在科学空间页面公开展示，请在玻尔网页端个人中心确认/开启（本轮未开浏览器，未做网页端操作）。
3. **后续热力图预览小组件**：直接消费 `output/example_loss_efficiency.json`（或运行时 `--out-json`）的 `speed_rpm[] / torque_nm[] / efficiency_pct[][] / feasible[][] / phase_current_a[][] / losses.* / limits / warnings`，契约见 `references/efficiency_map_json_contract.md`。
4. 若需要更严格的数值精度，可在后续版本增加：分数槽相带布局可选、单层绕组真实布局、时间谐波电流力波、更完整的铁损 Bertotti 三项式、效率网格插值与峰值功率/持续特性曲线；修改后需同步：测试 → lint（含暂存包）→ GitHub push → 重新安装本机副本并读回 sha256 → 玻尔新版本发布。
