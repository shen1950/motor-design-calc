#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""motor-design-calc: 电机设计与分析速算 CLI（6 个子命令，纯 Python 标准库）。

子命令：
  slot-pole-winding  极槽配合与绕组核算（q、极距、槽距角、单元电机、绕组系数、谐波、齿槽转矩阶次）
  force-wave         径向电磁力波阶次与频率速查（定/转子空间谐波相互作用）
  torque-ripple      转矩脉动阶次与 5/7 次谐波电流注入估算
  drive-matching     电机外特性与工况匹配选型（整车工况 + 直接转速-转矩需求 + 传动比匹配）
  control-init       电机控制参数初值（电流环/速度环 PI、MTPA、电压极限椭圆、弱磁边界）
  loss-efficiency    电机损耗与效率分布估算（转速-转矩网格，JSON/CSV/Markdown）

退出码约定：0 成功；2 输入参数缺失/非法；1 运行时内部错误。
所有输出均为简化解析模型估算，不替代有限元仿真、实测或最终选型确认。
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
import sys
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

TOOL_NAME = "motor-design-calc"
TOOL_VERSION = "1.0.0"

EXIT_OK = 0
EXIT_RUNTIME = 1
EXIT_INPUT = 2

DISCLAIMER = (
    "本工具输出为基于简化解析模型的工程估算，不能替代有限元仿真（FEA）、样机实测、标准试验或最终选型确认；"
    "公式适用条件与常见误用见 references/formulas.md。"
)
G_ACCEL = 9.80665


class InputError(Exception):
    """输入参数缺失或非法（退出码 2）。"""


class CnArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # type: ignore[override]
        self.print_usage(sys.stderr)
        zh = str(message)
        zh = zh.replace("the following arguments are required:", "缺少必填参数：")
        zh = zh.replace("the following arguments are required", "缺少必填参数")
        zh = zh.replace("unrecognized arguments:", "无法识别的参数：")
        zh = zh.replace("invalid choice:", "非法取值：")
        print(f"参数错误：{zh}", file=sys.stderr)
        raise SystemExit(EXIT_INPUT)


def enable_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def rnd(x: Optional[float], nd: int = 4) -> Optional[float]:
    if x is None:
        return None
    if isinstance(x, float) and (math.isnan(x) or math.isinf(x)):
        return None
    return round(float(x), nd)


def fmt(x: Any, nd: int = 2) -> str:
    if x is None:
        return "—"
    if isinstance(x, bool):
        return "是" if x else "否"
    if isinstance(x, int):
        return str(x)
    try:
        return f"{float(x):.{nd}f}"
    except (TypeError, ValueError):
        return str(x)


def md_table(headers: List[str], rows: List[List[Any]]) -> str:
    lines = ["| " + " | ".join(str(h) for h in headers) + " |"]
    lines.append("|" + "|".join(["---"] * len(headers)) + "|")
    for row in rows:
        cells = []
        for c in row:
            s = "" if c is None else str(c)
            cells.append(s.replace("|", "\\|").replace("\n", " "))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def md_bullets(title: str, items: List[str]) -> List[str]:
    if not items:
        return []
    out = [f"### {title}", ""]
    out.extend(f"- {it}" for it in items)
    out.append("")
    return out


def md_inputs(rows: List[Tuple[str, str, Any, str]]) -> List[str]:
    out = ["## 输入回显", ""]
    out.append(md_table(["参数", "符号", "数值", "单位"], [[a, b, c, d] for a, b, c, d in rows]))
    out.append("")
    return out


def md_footer(result: Dict[str, Any]) -> List[str]:
    out: List[str] = []
    out += md_bullets("假设与简化", result.get("assumptions", []))
    out += md_bullets("未评估项（需实测/仿真或补充参数）", result.get("not_evaluated", []))
    out += md_bullets("警告与提示", result.get("warnings", []))
    out += ["## 免责声明", "", result.get("disclaimer", DISCLAIMER), ""]
    return out


def need_float(
    value: Any,
    name: str,
    unit: str = "",
    allow_zero: bool = False,
    allow_negative: bool = False,
) -> float:
    if value is None:
        raise InputError(f"缺少必填参数 {name}" + (f"（单位：{unit}）" if unit else ""))
    if isinstance(value, str):
        value = value.strip()
        if value == "":
            raise InputError(f"缺少必填参数 {name}" + (f"（单位：{unit}）" if unit else ""))
    try:
        x = float(value)
    except (TypeError, ValueError):
        raise InputError(f"参数 {name} 不是有效数字：{value!r}")
    if not math.isfinite(x):
        raise InputError(f"参数 {name} 不是有限数值：{value!r}")
    if x < 0 and not allow_negative:
        raise InputError(f"参数 {name} 不能为负：{x}" + (f" {unit}" if unit else ""))
    if x == 0 and not allow_zero and not allow_negative:
        raise InputError(f"参数 {name} 必须大于 0" + (f"（{unit}）" if unit else ""))
    return x


def opt_float(
    value: Any,
    name: str,
    unit: str = "",
    allow_zero: bool = True,
    allow_negative: bool = False,
) -> Optional[float]:
    if value is None or (isinstance(value, str) and value.strip() == ""):
        return None
    return need_float(value, name, unit=unit, allow_zero=allow_zero, allow_negative=allow_negative)


def need_int(value: Any, name: str, min_val: int = 1, allow_zero: bool = False) -> int:
    if value is None or (isinstance(value, str) and value.strip() == ""):
        raise InputError(f"缺少必填参数 {name}")
    try:
        f = float(str(value).strip())
        x = int(round(f))
        if abs(f - x) > 1e-9:
            raise ValueError
    except (TypeError, ValueError):
        raise InputError(f"参数 {name} 必须是整数：{value!r}")
    if x < min_val or (x == 0 and not allow_zero):
        raise InputError(f"参数 {name} 必须 ≥ {min_val if not allow_zero else max(min_val, 0)}，收到 {x}")
    return x


def resolve_pole_pairs(a: Any, required: bool = True) -> Optional[int]:
    poles_raw = getattr(a, "poles", None)
    pp_raw = getattr(a, "pole_pairs", None)
    if poles_raw is not None and pp_raw is not None:
        p1 = need_int(pp_raw, "--pole-pairs 极对数 p", 1)
        poles = need_int(poles_raw, "--poles 极数 2p", 2)
        if poles != 2 * p1:
            raise InputError(f"--poles={poles} 与 --pole-pairs={p1} 不一致（应满足 2p = {2 * p1}）")
        return p1
    if pp_raw is not None:
        return need_int(pp_raw, "--pole-pairs 极对数 p", 1)
    if poles_raw is not None:
        poles = need_int(poles_raw, "--poles 极数 2p", 2)
        if poles % 2 != 0:
            raise InputError(f"--poles 极数 2p 必须为偶数，收到 {poles}")
        return poles // 2
    if required:
        raise InputError("缺少极数/极对数参数：请提供 --poles（极数 2p）或 --pole-pairs（极对数 p）")
    return None


def parse_grid(text: Optional[str], name: str, allow_zero: bool = True) -> List[float]:
    """解析逗号列表或 起:止:步长，返回数值列表（保持输入顺序）。"""
    if text is None or str(text).strip() == "":
        raise InputError(f"缺少必填参数 {name}（可用逗号列表如 1000,2000,3000 或 起:止:步长 如 0:6000:1000）")
    s = str(text).strip()
    vals: List[float] = []
    if ":" in s:
        parts = s.split(":")
        if len(parts) != 3:
            raise InputError(f"参数 {name} 的三段格式应为 起:止:步长，例如 0:6000:1000；收到 {s!r}")
        try:
            start, end, step = float(parts[0]), float(parts[1]), float(parts[2])
        except ValueError:
            raise InputError(f"参数 {name} 的 起:止:步长 必须为数字：{s!r}")
        if not (math.isfinite(start) and math.isfinite(end) and math.isfinite(step)):
            raise InputError(f"参数 {name} 含非有限数值")
        if step <= 0:
            raise InputError(f"参数 {name} 的步长必须 > 0")
        if end < start:
            raise InputError(f"参数 {name} 的终点必须 ≥ 起点")
        k = 0
        while True:
            v = start + k * step
            if v > end + 1e-9 * max(1.0, abs(end)):
                break
            vals.append(v)
            k += 1
            if k > 500:
                raise InputError(f"参数 {name} 生成点数超过 500，请减小范围或增大步长")
        if not vals:
            raise InputError(f"参数 {name} 未生成任何网格点")
    else:
        for tok in s.split(","):
            tok = tok.strip()
            if tok == "":
                continue
            try:
                vals.append(float(tok))
            except ValueError:
                raise InputError(f"参数 {name} 含非法数值：{tok!r}")
        if not vals:
            raise InputError(f"参数 {name} 为空")
        if len(vals) > 500:
            raise InputError(f"参数 {name} 点数超过 500，请缩减网格")
    for v in vals:
        if not math.isfinite(v):
            raise InputError(f"参数 {name} 含非有限数值")
        if v < 0 or (v == 0 and not allow_zero):
            raise InputError(f"参数 {name} 的取值必须 {'≥' if allow_zero else '>'} 0，收到 {v}")
    return [int(round(v)) if abs(v - round(v)) < 1e-9 else v for v in vals]


def parse_harmonic_list(text: Optional[str], name: str, allow_order_one: bool = False) -> List[Dict[str, float]]:
    """解析 "阶次:幅值百分比[:相位deg],..."（幅值相对于基波，单位 %）。"""
    if text is None or str(text).strip() == "":
        return []
    out: List[Dict[str, float]] = []
    for tok in str(text).split(","):
        tok = tok.strip()
        if not tok:
            continue
        parts = tok.split(":")
        if len(parts) not in (2, 3):
            raise InputError(f"参数 {name} 的条目应为 阶次:幅值百分比[:相位deg]，收到 {tok!r}")
        try:
            order_f = float(parts[0])
            order = int(round(order_f))
            if abs(order_f - order) > 1e-9:
                raise ValueError
            amp = float(parts[1])
            phase = float(parts[2]) if len(parts) == 3 else 0.0
        except ValueError:
            raise InputError(f"参数 {name} 的条目不是有效数字：{tok!r}")
        if order < 1 or (order == 1 and not allow_order_one):
            raise InputError(f"参数 {name} 的谐波阶次必须 ≥ 2（基波由模型内置），收到 {order}")
        if order % 2 == 0:
            raise InputError(f"参数 {name} 的谐波阶次 {order} 为偶数：三相对称半波对称绕组/电流通常只含奇次谐波")
        if amp < 0 or not math.isfinite(amp):
            raise InputError(f"参数 {name} 的幅值必须为非负有限数：{tok!r}")
        if not math.isfinite(phase):
            raise InputError(f"参数 {name} 的相位不是有限数：{tok!r}")
        out.append({"order": order, "amp_pct": amp, "phase_deg": phase})
    return out


# ---------------------------------------------------------------------------
# 共享电机数学：绕组星图、MTPA、工作点求解
# ---------------------------------------------------------------------------
def build_winding_layout(Q: int, p: int, m: int, layers: int, pitch: Optional[int]) -> Dict[str, Any]:
    if m < 2:
        raise InputError("相数 m 必须 ≥ 2")
    if Q % m != 0:
        raise InputError(f"槽数 Q={Q} 不能被相数 m={m} 整除，无法构成对称 {m} 相绕组（每相槽数需为整数）")
    tau = Fraction(Q, 2 * p)
    if pitch is not None:
        y = need_int(pitch, "--pitch 线圈节距（槽）", 1)
        if y > Q - 1:
            raise InputError(f"--pitch 节距 {y} 超出范围（1..{Q - 1}）")
    else:
        y = max(1, int(math.floor(float(tau) + 1e-9)))
    alpha_deg = 360.0 * p / Q
    belts = 2 * m
    assign: List[Tuple[int, int, int]] = []
    slot_angles: List[float] = []
    for s in range(Q):
        theta = (s * alpha_deg) % 360.0
        slot_angles.append(theta)
        k = int(math.floor((theta + 1e-7) / 60.0)) % belts
        j = k // 2
        if k % 2 == 0:
            phase = j % m
            sign = 1
        else:
            phase = (j - 1) % m
            sign = -1
        assign.append((s, phase, sign))
    counts = [sum(1 for _, ph, _ in assign if ph == pi) for pi in range(m)]
    balanced = all(c == Q // m for c in counts) and len(counts) > 0
    return {
        "Q": Q,
        "p": p,
        "m": m,
        "layers": layers,
        "pitch": y,
        "tau": tau,
        "alpha_deg": alpha_deg,
        "assign": assign,
        "slot_angles": slot_angles,
        "balanced": balanced,
        "phase_upper_counts": counts,
    }


def _coil_phasor(s: int, y: int, Q: int, p: int, order: int) -> complex:
    # 谐波 order 下槽 s 与槽 s+y 的电势相量差（电角度 = order * p * 2π s / Q）
    w = 2.0 * math.pi * order * p / Q
    a1 = w * s
    a2 = w * (s + y)
    return complex(math.cos(a1) - math.cos(a2), math.sin(a1) - math.sin(a2))


def winding_factor(layout: Dict[str, Any], order: int) -> Tuple[float, float, Optional[float]]:
    """返回 (kw, kp, kd)；kw 为槽星图相量和归一化结果，kd = kw / kp。"""
    Q, p, y = layout["Q"], layout["p"], layout["pitch"]
    acc = 0j
    n = 0
    for s, ph, sg in layout["assign"]:
        if ph == 0:
            acc += sg * _coil_phasor(s, y, Q, p, order)
            n += 1
    kw = abs(acc) / (2.0 * n) if n else 0.0
    kp = abs(math.sin(order * y * math.pi * p / Q))
    kd = (kw / kp) if kp > 1e-9 else None
    return kw, kp, kd


def mmf_space_harmonics(
    layout: Dict[str, Any], max_order: int, threshold: float
) -> List[Dict[str, Any]]:
    """由双层 60° 相带绕组星图求空间阶次（极对数）谐波，带转向判定。

    平衡正序电流 phasor I_phase = exp(-j 2π phase/m)。空间阶次 m（极对数）的
    正向行波系数取 e^{+jmθ} 项，反向行波取 e^{-jmθ} 项；幅值按 2*(Q/m) 归一化。
    """
    Q, p, y, m = layout["Q"], layout["p"], layout["pitch"], layout["m"]
    Iph = [complex(math.cos(-2.0 * math.pi * ph / m), math.sin(-2.0 * math.pi * ph / m)) for ph in range(m)]
    norm = 2.0 * Q
    comps: List[Dict[str, Any]] = []
    for mord in range(1, max_order + 1):
        w = 2.0 * math.pi * mord / Q
        c_fwd = 0j
        c_bwd = 0j
        for s, ph, sg in layout["assign"]:
            e_up_p = complex(math.cos(w * s), math.sin(w * s))
            e_lo_p = complex(math.cos(w * (s + y)), math.sin(w * (s + y)))
            e_up_m = complex(math.cos(-w * s), math.sin(-w * s))
            e_lo_m = complex(math.cos(-w * (s + y)), math.sin(-w * (s + y)))
            side_p = sg * (e_up_p - e_lo_p)
            side_m = sg * (e_up_m - e_lo_m)
            c_fwd += Iph[ph] * side_p
            c_bwd += Iph[ph] * side_m
        kw_fwd = abs(c_fwd) / norm
        kw_bwd = abs(c_bwd) / norm
        if max(kw_fwd, kw_bwd) < threshold:
            continue
        if kw_fwd >= kw_bwd:
            signed = mord
            kw = kw_fwd
            direction = "正向（与基波同向）"
        else:
            signed = -mord
            kw = kw_bwd
            direction = "反向"
        comps.append({"signed_order": signed, "order_abs": mord, "kw": kw, "direction": direction})
    comps.sort(key=lambda c: (-c["kw"], c["order_abs"]))
    return comps


def torque_from_idq(p: int, psi: float, Ld: float, Lq: float, id_: float, iq_: float) -> float:
    return 1.5 * p * (psi * iq_ + (Ld - Lq) * id_ * iq_)


def mtpa_for_current(p: int, psi: float, Ld: float, Lq: float, I: float) -> Tuple[float, float, float, float]:
    """给定电流幅值（峰值, A），返回 (id, iq, torque, beta_deg)。β 为电流角（自 q 轴转向 -d 轴）。"""
    if I <= 0:
        return 0.0, 0.0, 0.0, 0.0
    if abs(Lq - Ld) < 1e-12:
        return 0.0, I, 1.5 * p * psi * I, 0.0

    def obj(beta: float) -> float:
        id_ = -I * math.sin(beta)
        iq_ = I * math.cos(beta)
        return torque_from_idq(p, psi, Ld, Lq, id_, iq_)

    lo, hi = -math.pi / 2.0, math.pi / 2.0
    gr = (math.sqrt(5.0) - 1.0) / 2.0
    c = hi - gr * (hi - lo)
    d = lo + gr * (hi - lo)
    fc, fd = obj(c), obj(d)
    for _ in range(70):
        if fc < fd:
            lo = c
            c = d
            fc = fd
            d = lo + gr * (hi - lo)
            fd = obj(d)
        else:
            hi = d
            d = c
            fd = fc
            c = hi - gr * (hi - lo)
            fc = obj(c)
    beta = 0.5 * (lo + hi)
    best_beta, best_T = beta, obj(beta)
    for cand in (0.0, -math.pi / 2.0, math.pi / 2.0):
        val = obj(cand)
        if val > best_T:
            best_T, best_beta = val, cand
    id_ = -I * math.sin(best_beta)
    iq_ = I * math.cos(best_beta)
    return id_, iq_, best_T, math.degrees(best_beta)


def current_for_torque(p: int, psi: float, Ld: float, Lq: float, T: float) -> Tuple[float, float, float]:
    """给定电动转矩 T（N·m），求 MTPA 电流 (id, iq, I_peak)。T=0 返回 0 电流。"""
    if T == 0:
        return 0.0, 0.0, 0.0
    if T < 0:
        raise InputError("当前版本仅支持电动工况（转矩 ≥ 0），不支持发电/制动转矩回算")
    if psi <= 0:
        raise InputError("永磁磁链 --flux-wb 必须 > 0")
    lo = 0.0
    hi = max(1.0, abs(T) / (1.5 * p * psi) * 1.05)
    for _ in range(80):
        if mtpa_for_current(p, psi, Ld, Lq, hi)[2] >= T:
            break
        hi *= 2.0
        if hi > 1e7:
            raise InputError("无法在合理电流范围内求得该转矩，请检查转矩单位与 ψf/Ld/Lq 参数")
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if mtpa_for_current(p, psi, Ld, Lq, mid)[2] < T:
            lo = mid
        else:
            hi = mid
    I = 0.5 * (lo + hi)
    id_, iq_, _T, _beta = mtpa_for_current(p, psi, Ld, Lq, I)
    return id_, iq_, I


def voltage_phase_peak(
    Rs: float, Ld: float, Lq: float, psi: float, p: int, n_rpm: float, id_: float, iq_: float
) -> float:
    omega_e = 2.0 * math.pi * n_rpm / 60.0 * p
    vd = Rs * id_ - omega_e * Lq * iq_
    vq = Rs * iq_ + omega_e * (psi + Ld * id_)
    return math.hypot(vd, vq)


def base_speed_from_idq(
    p: int, Rs: float, psi: float, Ld: float, Lq: float, id_: float, iq_: float, vmax: float
) -> float:
    """在固定工作点 (id, iq) 下，电压相量幅值达到 vmax 时的电角速度 ω_e（rad/s）。"""
    A = psi + Ld * id_
    a = (Lq * iq_) ** 2 + A ** 2
    b = 2.0 * Rs * iq_ * (A - Lq * id_)
    c = Rs ** 2 * (id_ ** 2 + iq_ ** 2) - vmax ** 2
    if a <= 1e-15:
        return 0.0
    disc = b * b - 4.0 * a * c
    if disc < 0:
        return 0.0
    return (-b + math.sqrt(disc)) / (2.0 * a)


def solve_operating_point(
    p: int,
    psi: float,
    Ld: float,
    Lq: float,
    Rs: float,
    T: float,
    n_rpm: float,
    Vmax: Optional[float],
    Imax: Optional[float],
) -> Dict[str, Any]:
    """在给定转速与转矩需求下，求满足电流极限与电压极限的最小电流工作点（MTPA / 弱磁）。"""
    omega_e = 2.0 * math.pi * n_rpm / 60.0 * p
    if T == 0:
        iq_ = 0.0
        id_ = 0.0
        v = voltage_phase_peak(Rs, Ld, Lq, psi, p, n_rpm, 0.0, 0.0) if Vmax is not None else 0.0
        feasible = True
        if Vmax is not None and v > Vmax + 1e-9:
            feasible = False
            if Ld > 1e-12:
                id_ = min(0.0, -psi / Ld)
                v = voltage_phase_peak(Rs, Ld, Lq, psi, p, n_rpm, id_, 0.0)
                feasible = v <= Vmax + 1e-9 and (Imax is None or abs(id_) <= Imax + 1e-9)
        return {
            "feasible": feasible,
            "field_weakening": False,
            "id_a": id_,
            "iq_a": iq_,
            "current_a": abs(id_),
            "current_angle_deg": 0.0 if id_ == 0 else 90.0,
            "voltage_v": v,
            "voltage_active": Vmax is not None,
            "reason": None if feasible else "电压极限不可达",
        }

    id_m, iq_m, I_m = current_for_torque(p, psi, Ld, Lq, T)

    def eval_id(idv: float) -> Optional[Dict[str, float]]:
        denom = psi + (Ld - Lq) * idv
        if denom <= 1e-12:
            return None
        iq_ = T / (1.5 * p * denom)
        if iq_ <= 0:
            return None
        cur = math.hypot(idv, iq_)
        v = voltage_phase_peak(Rs, Ld, Lq, psi, p, n_rpm, idv, iq_)
        return {"id": idv, "iq": iq_, "current": cur, "voltage": v}

    base_pt = eval_id(id_m)
    ok_cur = Imax is None or (base_pt is not None and base_pt["current"] <= Imax + 1e-9)
    ok_vol = Vmax is None or (base_pt is not None and base_pt["voltage"] <= Vmax + 1e-9)
    if base_pt is not None and ok_cur and ok_vol:
        return {
            "feasible": True,
            "field_weakening": False,
            "id_a": base_pt["id"],
            "iq_a": base_pt["iq"],
            "current_a": base_pt["current"],
            "current_angle_deg": math.degrees(math.atan2(-base_pt["id"], base_pt["iq"])),
            "voltage_v": base_pt["voltage"],
            "voltage_active": Vmax is not None,
            "reason": None,
        }

    if Vmax is None:
        return {
            "feasible": False,
            "field_weakening": False,
            "id_a": id_m,
            "iq_a": iq_m,
            "current_a": I_m,
            "current_angle_deg": math.degrees(math.atan2(-id_m, iq_m)),
            "voltage_v": None,
            "voltage_active": False,
            "reason": "超过电流极限（未给电压极限）",
        }

    if Imax is not None:
        id_floor = -Imax
    else:
        id_floor = -(3.0 * psi / max(Ld, 1e-12) + 3.0 * abs(id_m) + 10.0)
    if id_floor >= id_m:
        id_floor = id_m - max(1e-3, abs(id_m))

    n_scan = 400
    best: Optional[Dict[str, float]] = None
    prev_pt: Optional[Dict[str, float]] = None
    prev_node: Optional[float] = None
    best_node = None
    for k in range(n_scan + 1):
        idv = id_floor + (id_m - id_floor) * k / n_scan
        pt = eval_id(idv)
        if pt is None:
            continue
        if Imax is not None and pt["current"] > Imax + 1e-9:
            prev_pt, prev_node = pt, idv
            continue
        if pt["voltage"] <= Vmax + 1e-9:
            if best is None or pt["current"] < best["current"]:
                best = pt
                best_node = idv
            break
        prev_pt, prev_node = pt, idv

    if best is None and prev_pt is not None and best_node is None and prev_node is not None:
        return {
            "feasible": False,
            "field_weakening": True,
            "id_a": id_m,
            "iq_a": iq_m,
            "current_a": I_m,
            "current_angle_deg": math.degrees(math.atan2(-id_m, iq_m)),
            "voltage_v": voltage_phase_peak(Rs, Ld, Lq, psi, p, n_rpm, id_m, iq_m),
            "voltage_active": True,
            "reason": "电压/电流极限下不可达",
        }
    if best is None:
        return {
            "feasible": False,
            "field_weakening": True,
            "id_a": id_m,
            "iq_a": iq_m,
            "current_a": I_m,
            "current_angle_deg": math.degrees(math.atan2(-id_m, iq_m)),
            "voltage_v": None,
            "voltage_active": True,
            "reason": "电压/电流极限下不可达",
        }

    # 在最优可行点与相邻不可行点（更接近 MTPA 的一侧）之间做黄金分割求最小电流
    lo = best_node
    hi = best_node
    step = (id_m - id_floor) / n_scan
    cand_hi = min(id_m, best_node + step)
    if cand_hi > best_node:
        hi = cand_hi
    def cur_obj(idv: float) -> float:
        pt = eval_id(idv)
        if pt is None:
            return 1e18
        if Imax is not None and pt["current"] > Imax + 1e-9:
            return 1e18
        if pt["voltage"] > Vmax + 1e-9:
            return 1e18
        return pt["current"]
    gr = (math.sqrt(5.0) - 1.0) / 2.0
    a_, b_ = lo, hi
    c_ = b_ - gr * (b_ - a_)
    d_ = a_ + gr * (b_ - a_)
    fc, fd = cur_obj(c_), cur_obj(d_)
    for _ in range(50):
        if fc > fd:
            a_ = c_
            c_ = d_
            fc = fd
            d_ = a_ + gr * (b_ - a_)
            fd = cur_obj(d_)
        else:
            b_ = d_
            d_ = c_
            fd = fc
            c_ = b_ - gr * (b_ - a_)
            fc = cur_obj(c_)
    best_id = 0.5 * (a_ + b_)
    final = eval_id(best_id)
    if final is None or final["voltage"] > Vmax + 1e-9 or (Imax is not None and final["current"] > Imax + 1e-9):
        final = best
    return {
        "feasible": True,
        "field_weakening": True,
        "id_a": final["id"],
        "iq_a": final["iq"],
        "current_a": final["current"],
        "current_angle_deg": math.degrees(math.atan2(-final["id"], final["iq"])),
        "voltage_v": final["voltage"],
        "voltage_active": True,
        "reason": None,
    }


# ---------------------------------------------------------------------------
# 子命令 1：slot-pole-winding
# ---------------------------------------------------------------------------
def cmd_slot_pole_winding(a: argparse.Namespace) -> Tuple[Dict[str, Any], str]:
    Q = need_int(a.slots, "--slots 槽数 Q", 2)
    poles = need_int(a.poles, "--poles 极数 2p", 2)
    if poles % 2 != 0:
        raise InputError(f"--poles 极数 2p 必须为偶数，收到 {poles}")
    p = poles // 2
    m = 3 if a.phases is None else need_int(a.phases, "--phases 相数 m", 2)
    layers = 2 if a.layers is None else need_int(a.layers, "--layers 绕组层数", 1)
    if layers not in (1, 2):
        raise InputError("--layers 仅支持 1（单层）或 2（双层）")
    max_harm = 25 if a.max_harmonic is None else need_int(a.max_harmonic, "--max-harmonic 最高谐波次数", 3)
    if max_harm > 199:
        raise InputError("--max-harmonic 上限 199")

    layout = build_winding_layout(Q, p, m, layers, a.pitch)
    y = layout["pitch"]
    tau = layout["tau"]
    alpha_deg = layout["alpha_deg"]

    q = Fraction(Q, 2 * p * m)
    b_int = q.numerator // q.denominator
    is_integer_q = q.denominator == 1
    if is_integer_q:
        c_rem, d_den = None, None
        q_type = "整数槽"
        q_str = str(q.numerator)
    else:
        c_rem = q.numerator - b_int * q.denominator
        d_den = q.denominator
        q_type = "分数槽"
        q_str = f"{b_int}+{c_rem}/{d_den}"

    t = math.gcd(Q, p)
    Q_unit, p_unit = Q // t, p // t

    kw1, kp1, kd1 = winding_factor(layout, 1)

    warnings: List[str] = []
    if not layout["balanced"]:
        warnings.append(
            f"槽星图分配后各相上层边数 {layout['phase_upper_counts']} 不完全相等，可能不是对称绕组，结果仅供参考"
        )
    if q < 0.5:
        warnings.append(f"每极每相槽数 q={q_str} < 0.5，属极端分数槽，谐波含量大，结果仅供初步估算")
    if layers == 1:
        warnings.append("单层绕组按等效双层 60° 相带槽星图计算分布/短距系数；特殊单层（同心式等）布局请按教材核对")
    if y != tau and abs(y - float(tau)) > 1e-9:
        warnings.append(f"线圈节距 y={y} 槽 ≠ 极距 τ={float(tau):.4f} 槽，为短距/长距绕组，已计入短距系数")
    if kd1 is None:
        warnings.append("基波短距系数接近 0，无法给出分布系数 kd（节距选取可能使基波抵消）")
    if not is_integer_q and kp1 > 0:
        warnings.append(
            "分数槽的分布系数按槽星图矢量合成计算（kd = kw / kp）；与部分教材中等效槽数解析式可能因布局约定不同略有差异，使用前请核对"
        )

    harmonics: List[Dict[str, Any]] = []
    for nu in range(1, max_harm + 1, 2):
        kw, kp, kd = winding_factor(layout, nu)
        triplen = nu % 3 == 0
        note = "基波" if nu == 1 else ("3 的倍数次（三相对称电流下线电压中抵消，相电势存在）" if triplen else "")
        harmonics.append(
            {
                "order": nu,
                "kw": rnd(kw, 6),
                "kd": rnd(kd, 6),
                "kp": rnd(kp, 6),
                "is_triplen": triplen,
                "note": note,
            }
        )

    q_over_p = Fraction(Q, p)
    tooth_harmonics: Dict[str, Any] = {
        "q_over_p": float(q_over_p),
        "q_over_p_is_integer": q_over_p.denominator == 1,
        "orders": [],
        "note": "",
    }
    if q_over_p.denominator == 1:
        base = int(q_over_p)
        seen = set()
        for k in (1, 2, 3):
            for cand in (k * base - 1, k * base + 1):
                if cand >= 1 and cand % 2 == 1 and cand not in seen:
                    seen.add(cand)
                    kw_t, kp_t, kd_t = winding_factor(layout, cand)
                    tooth_harmonics["orders"].append(
                        {"order": cand, "kw": rnd(kw_t, 6), "kd": rnd(kd_t, 6), "kp": rnd(kp_t, 6)}
                    )
        tooth_harmonics["orders"].sort(key=lambda x: x["order"])
        tooth_harmonics["note"] = "整数槽：齿谐波次数 ν = k·(Q/p) ± 1 = k·2mq ± 1，其中 Q/p = 2mq；其绕组系数幅值与基波相同（槽星图混叠）"
    else:
        tooth_harmonics["note"] = (
            f"分数槽：Q/p = {q_over_p.numerator}/{q_over_p.denominator} 非整数，2mq±1 不是整数阶次；"
            "EMF 谐波按槽星图逐次计算列于 harmonics，气隙磁导齿谐波与力波阶次见 force-wave（未自动评估）"
        )

    g_qp = math.gcd(Q, poles)
    N_c = Q * poles // g_qp
    per_slot = poles // g_qp
    cogging = {
        "lcm_q_2p": N_c,
        "order_per_mech_rev": N_c,
        "periods_per_slot_pitch": per_slot,
        "note": "齿槽转矩基波每机械转 LCM(Q,2p) 个周期；每槽距 2p/gcd(Q,2p) 个周期；未考虑斜槽/磁极整形等削弱措施",
    }
    speed_rpm = opt_float(a.speed_rpm, "--speed-rpm 转速", allow_zero=False)
    if speed_rpm is not None:
        cogging["speed_rpm"] = speed_rpm
        cogging["frequency_hz"] = rnd(N_c * speed_rpm / 60.0, 4)
        cogging["frequency_formula"] = "f = LCM(Q,2p) · n / 60"

    assumptions = [
        "槽星图按双层 60° 相带、每槽上层边按槽电角度落入的 60° 区间分配相位与正负号（m 相通用）",
        "绕组系数为相量合成结果：kw=ν 次合成磁势（或电势）与最大可能值之比；kd=kw/kp",
        "仅考虑奇次谐波（三相对称、半波对称假设）；3 的倍数次相电势存在但线电压抵消",
        "齿槽转矩阶次仅由 Q 与 2p 的最小公倍数决定，未计斜槽、极弧/磁钢形状、饱和等实际削弱",
    ]
    not_evaluated = [
        "磁路饱和、漏磁、槽口宽度对谐波幅值的影响（需有限元或实测）",
        "各谐波幅值的绝对值（仅输出绕组系数/相对关系，未含磁密与电流）",
        "斜槽/磁极分段对齿槽转矩与谐波的削弱系数",
    ]

    result: Dict[str, Any] = {
        "schema": "motor-design-calc/slot-pole-winding/v1",
        "tool": TOOL_NAME,
        "version": TOOL_VERSION,
        "command": "slot-pole-winding",
        "disclaimer": DISCLAIMER,
        "metadata": {"generated_at": now_utc()},
        "inputs": {
            "slots_Q": Q,
            "poles_2p": poles,
            "pole_pairs_p": p,
            "phases_m": m,
            "layers": layers,
            "pitch_slots": y,
            "pitch_source": "用户指定" if a.pitch is not None else "默认（floor(极距)）",
            "max_harmonic": max_harm,
            "speed_rpm": speed_rpm,
        },
        "q": {
            "value": rnd(float(q), 6),
            "fraction": f"{q.numerator}/{q.denominator}",
            "display": q_str,
            "type": q_type,
            "integer_part": b_int,
            "remainder": c_rem,
            "denominator": d_den,
        },
        "pole_pairs": p,
        "pole_pitch_slots": rnd(float(tau), 6),
        "slot_angle_electrical_deg": rnd(alpha_deg, 6),
        "coil_pitch_slots": y,
        "coil_pitch_is_full": abs(y - float(tau)) < 1e-9,
        "unit_machine": {
            "t_gcd_Q_p": t,
            "slots": Q_unit,
            "pole_pairs": p_unit,
            "poles": 2 * p_unit,
        },
        "balanced_layout": layout["balanced"],
        "winding_factors": {
            "fundamental": {"kw": rnd(kw1, 6), "kd": rnd(kd1, 6), "kp": rnd(kp1, 6)}
        },
        "harmonics": harmonics,
        "tooth_harmonics": tooth_harmonics,
        "cogging_torque": cogging,
        "assumptions": assumptions,
        "warnings": warnings,
        "not_evaluated": not_evaluated,
    }

    lines: List[str] = [
        "# 电机设计与分析速算：极槽配合与绕组核算（slot-pole-winding）",
        "",
        f"> {DISCLAIMER}",
        "",
    ]
    lines += md_inputs(
        [
            ("槽数", "Q", Q, "槽"),
            ("极数", "2p", poles, "极（p = 极对数）"),
            ("相数", "m", m, "相"),
            ("绕组层数", "layers", layers, "层"),
            ("线圈节距", "y", y, "槽（" + ("用户指定" if a.pitch is not None else "默认 floor(τ)") + "）"),
            ("最高谐波次数", "ν_max", max_harm, "次"),
        ]
    )
    lines += [
        "## 极槽配合",
        "",
        md_table(
            ["指标", "数值", "单位 / 说明"],
            [
                ["每极每相槽数 q = Q/(2pm)", f"{fmt(float(q), 4)}（{q_str}）", f"{q_type}（分数形式 {q.numerator}/{q.denominator}）"],
                ["极距 τ = Q/(2p)", fmt(float(tau), 4), "槽"],
                ["槽距角 α = 360°·p/Q", fmt(alpha_deg, 3), "电角度 (°)"],
                ["单元电机数 t = gcd(Q, p)", t, "-"],
                ["单元电机", f"{Q_unit} 槽 / {2 * p_unit} 极", f"Q'={Q_unit}, p'={p_unit}"],
                ["齿槽转矩基波阶次", N_c, "每机械转周期数 = LCM(Q, 2p)"],
                ["每槽距齿槽周期数", per_slot, "= 2p / gcd(Q, 2p)"],
                [
                    "齿槽转矩基波频率",
                    fmt(cogging.get("frequency_hz"), 3) if speed_rpm is not None else "需 --speed-rpm",
                    "Hz（f = LCM·n/60）" if speed_rpm is not None else "给出转速后计算",
                ],
            ],
        ),
        "",
        "## 基波绕组系数",
        "",
        md_table(
            ["分布系数 kd1", "短距系数 kp1", "绕组系数 kw1 = kd1·kp1"],
            [[fmt(kd1, 4), fmt(kp1, 4), fmt(kw1, 4)]],
        ),
        "",
        f"## 谐波绕组系数（奇次，1..{max_harm}）",
        "",
        md_table(
            ["次数 ν", "绕组系数 kw", "分布系数 kd", "短距系数 kp", "备注"],
            [
                [h["order"], fmt(h["kw"], 4), fmt(h["kd"], 4), fmt(h["kp"], 4), h["note"] or ""]
                for h in harmonics
            ],
        ),
        "",
        "## 齿谐波与齿槽转矩阶次",
        "",
    ]
    if tooth_harmonics["orders"]:
        lines.append(
            md_table(
                ["齿谐波次数 ν", "绕组系数 kw", "分布系数 kd", "短距系数 kp"],
                [[o["order"], fmt(o["kw"], 4), fmt(o["kd"], 4), fmt(o["kp"], 4)] for o in tooth_harmonics["orders"]],
            )
        )
        lines.append("")
    lines.append(f"- {tooth_harmonics['note']}")
    lines.append(f"- 齿槽转矩：{cogging['note']}")
    lines.append("")
    lines += md_footer(result)
    return result, "\n".join(lines)


# ---------------------------------------------------------------------------
# 子命令 2：force-wave
# ---------------------------------------------------------------------------
def parse_mode_freqs(text: Optional[str]) -> Dict[int, float]:
    out: Dict[int, float] = {}
    if text is None or str(text).strip() == "":
        return out
    for tok in str(text).split(","):
        tok = tok.strip()
        if not tok:
            continue
        parts = tok.split(":")
        if len(parts) != 2:
            raise InputError(f"--mode-freqs 条目应为 阶次:模态频率Hz，收到 {tok!r}")
        try:
            order_f = float(parts[0])
            order = int(round(order_f))
            if abs(order_f - order) > 1e-9 or order < 0:
                raise ValueError
            hz = float(parts[1])
            if not math.isfinite(hz) or hz <= 0:
                raise ValueError
        except ValueError:
            raise InputError(f"--mode-freqs 条目非法（需 阶次:模态频率Hz 且频率>0）：{tok!r}")
        out[order] = hz
    return out


def cmd_force_wave(a: argparse.Namespace) -> Tuple[Dict[str, Any], str]:
    Q = need_int(a.slots, "--slots 槽数 Q", 2)
    poles = need_int(a.poles, "--poles 极数 2p", 2)
    if poles % 2 != 0:
        raise InputError(f"--poles 极数 2p 必须为偶数，收到 {poles}")
    p = poles // 2
    m = 3 if a.phases is None else need_int(a.phases, "--phases 相数 m", 2)
    layers = 2 if a.layers is None else need_int(a.layers, "--layers 绕组层数", 1)
    if layers not in (1, 2):
        raise InputError("--layers 仅支持 1 或 2")
    speed_rpm = opt_float(a.speed_rpm, "--speed-rpm 转速", allow_zero=False)
    f1_in = opt_float(a.f1_hz, "--f1-hz 基波电频率", allow_zero=False)
    if speed_rpm is None and f1_in is None:
        raise InputError("至少提供 --speed-rpm（转速 rpm）或 --f1-hz（基波电频率 Hz）之一，用于把频率系数换算为 Hz")
    warnings: List[str] = []
    f1_hz = p * speed_rpm / 60.0 if speed_rpm is not None else float(f1_in)
    if speed_rpm is not None:
        speed_equiv = speed_rpm
        if f1_in is not None and abs(f1_in - f1_hz) / max(f1_hz, 1e-9) > 0.02:
            warnings.append(
                f"--f1-hz={f1_in} Hz 与由 --speed-rpm={speed_rpm} 推算的 f1={f1_hz:.3f} Hz 不一致（>2%），已按转速计算"
            )
    else:
        speed_equiv = 60.0 * f1_hz / p
        warnings.append(f"未给 --speed-rpm，已用 --f1-hz={f1_in} 反推等效转速 {speed_equiv:.1f} rpm 用于频率换算")

    order_limit = 24 if a.order_limit is None else need_int(a.order_limit, "--order-limit 空间阶次上限", 1)
    if order_limit > 500:
        raise InputError("--order-limit 上限 500")
    k_limit = 8 if a.max_stator_harmonics is None else need_int(a.max_stator_harmonics, "--max-stator-harmonics 定子谐波数上限", 1)
    kw_threshold = 0.02 if a.kw_threshold is None else need_float(a.kw_threshold, "--kw-threshold 谐波阈值", allow_zero=True)
    mode_freqs = parse_mode_freqs(a.mode_freqs)

    layout = build_winding_layout(Q, p, m, layers, a.pitch)
    if not layout["balanced"]:
        warnings.append(f"槽星图各相上层边数 {layout['phase_upper_counts']} 不一定相等，非对称绕组的谐波分析仅供参考")
    y = layout["pitch"]
    if a.layers == 1:
        warnings.append("单层绕组按等效双层 60° 相带绕组星图推导空间谐波")

    # 定子空间谐波：可由用户显式给出带符号极对数阶次，否则由绕组星图推导
    if a.stator_orders is not None and str(a.stator_orders).strip() != "":
        st_list: List[Dict[str, Any]] = []
        for tok in str(a.stator_orders).split(","):
            tok = tok.strip()
            if not tok:
                continue
            try:
                signed = int(tok)
            except ValueError:
                raise InputError(f"--stator-orders 条目必须为带符号整数（极对数阶次），收到 {tok!r}")
            if signed == 0:
                raise InputError("--stator-orders 不能包含 0 阶；0 阶由基波与基波相互作用产生")
            st_list.append(
                {"signed_order": signed, "order_abs": abs(signed), "kw": None, "direction": "用户指定（正=正向，负=反向）"}
            )
        stator_source = "用户显式指定"
    else:
        derived = mmf_space_harmonics(layout, order_limit, kw_threshold)
        derived.sort(key=lambda c: (c["order_abs"], -c["kw"]))
        st_list = derived[:k_limit]
        stator_source = f"由 {Q} 槽/{poles} 极双层 60° 相带绕组星图推导（阈值 kw≥{kw_threshold}，最多 {k_limit} 个）"
        if not st_list:
            raise InputError("未推导出任何定子空间谐波，请检查极槽配合或显式给出 --stator-orders")
        if not any(c["signed_order"] == p or c["signed_order"] == -p for c in st_list):
            warnings.append(f"推导结果中未包含基波极对数阶次 p={p}，请核对绕组的对称性与相带分配")

    # 转子谐波（极对数阶次，默认仅 PM 基波 p；均随转子同步旋转，f_r = ν·n/60）
    if a.rotor_orders is not None and str(a.rotor_orders).strip() != "":
        rotor_orders: List[int] = []
        for tok in str(a.rotor_orders).split(","):
            tok = tok.strip()
            if not tok:
                continue
            try:
                ov = abs(int(tok))
            except ValueError:
                raise InputError(f"--rotor-orders 条目必须为整数极对数阶次，收到 {tok!r}")
            if ov == 0:
                raise InputError("--rotor-orders 不能包含 0")
            rotor_orders.append(ov)
        rotor_source = "用户显式指定"
    else:
        rotor_orders = [p]
        rotor_source = "默认仅转子永磁基波（极对数 p）"

    rows: List[Dict[str, Any]] = []
    for st in st_list:
        mu = st["signed_order"]
        for nu in rotor_orders:
            fr_factor = nu / p
            for rel, sign in (("|μ+ν|", 1), ("|μ-ν|", -1)):
                order_r = abs(mu + sign * nu)
                f_factor = abs(1.0 + sign * fr_factor)
                mech_order = int(round(f_factor * p))
                f_hz = f_factor * f1_hz
                notes: List[str] = []
                if order_r == 0:
                    notes.append("0 阶均匀径向力（呼吸模态）")
                if order_r == 1:
                    notes.append("空间 1 阶不平衡径向力")
                if f_factor == 0:
                    notes.append("静态力（频率为 0，不随转速交变）")
                rows.append(
                    {
                        "stator_order": mu,
                        "stator_kw": st["kw"],
                        "rotor_order": nu,
                        "relation": rel,
                        "force_order": order_r,
                        "freq_factor_f1": rnd(f_factor, 6),
                        "frequency_hz": rnd(f_hz, 4),
                        "mech_order": mech_order,
                        "note": "；".join(notes),
                    }
                )
    rows.sort(key=lambda r: (r["force_order"], r["freq_factor_f1"], r["stator_order"], r["rotor_order"]))
    # 去重（同阶次+同频率系数+同机械阶次）
    seen = set()
    uniq_rows: List[Dict[str, Any]] = []
    for r in rows:
        key = (r["force_order"], r["freq_factor_f1"], r["mech_order"])
        if key in seen:
            continue
        seen.add(key)
        uniq_rows.append(r)
    rows = uniq_rows

    resonance_candidates: List[Dict[str, Any]] = []
    if mode_freqs:
        for r in rows:
            r_mod = r["force_order"]
            if r_mod in mode_freqs and r["mech_order"] > 0:
                f_mode = mode_freqs[r_mod]
                n_res = 60.0 * f_mode / r["mech_order"]
                resonance_candidates.append(
                    {
                        "mode_order": r_mod,
                        "mode_frequency_hz": f_mode,
                        "force_order": r["force_order"],
                        "mech_order": r["mech_order"],
                        "excitation_frequency_factor_f1": r["freq_factor_f1"],
                        "resonant_speed_rpm": rnd(n_res, 1),
                    }
                )
        matched_modes = {rc["mode_order"] for rc in resonance_candidates}
        for mo in sorted(mode_freqs.keys()):
            if mo not in matched_modes:
                warnings.append(f"--mode-freqs 中阶次 {mo} 在本次力波表中没有匹配的力波阶次（或机械阶次为 0），无法换算共振转速")
    else:
        warnings.append(
            "未提供模态频率（--mode-freqs 阶次:Hz），无法给出共振转速区间；需锤击/激振模态试验或有限元模态分析。"
            "关系式：n_res = 60·f_mode / m_mech（rpm），m_mech 为力波机械阶次"
        )

    assumptions = [
        "麦克斯韦径向应力 σ_r ≈ B_r²/(2μ0)：径向力波由定子与转子径向磁密空间谐波两两乘积产生",
        "力波阶次 r = |μ ± ν|（μ、ν 为带符号极对数阶次，负号表示反向旋转）；力波频率 f = |f_s ± f_r|",
        "定子磁势空间谐波由平衡正弦三相电流产生的绕组星图推导（f_s = f1，转向由带符号阶次表示）",
        "转子谐波均随转子同步旋转：f_r = ν·n/60 = (ν/p)·f1；默认转子仅含永磁基波 p，转子磁极形状谐波/斜极/偏心需用 --rotor-orders 另行指定",
        "假设连续光滑气隙（磁导恒定）、铁心磁导无穷大、不计饱和、齿槽磁导调制、偏心与端部效应；未计入轴向模态与阻尼",
        "定/转子谐波采用理想正弦电流与理想磁极磁势，谐波幅值以相对绕组系数表示，力波幅值未计算（仅阶次与频率对应关系）",
    ]
    not_evaluated = [
        "各力波幅值（N/m²）与结构响应（需有限元电磁场 + 结构谐响应/模态分析）",
        "定子/机壳模态振型与模态频率（需锤击 FRF 或有限元模态，可经 --mode-freqs 输入后换算共振转速）",
        "转子磁极形状谐波、斜极、偏心、饱和、齿槽磁导调制引起的附加力波",
        "时间谐波电流（PWM/5、7 次等）对应的力波（如需分析，可在 --stator-orders 中显式给出或另行扩展）",
    ]

    result: Dict[str, Any] = {
        "schema": "motor-design-calc/force-wave/v1",
        "tool": TOOL_NAME,
        "version": TOOL_VERSION,
        "command": "force-wave",
        "disclaimer": DISCLAIMER,
        "metadata": {"generated_at": now_utc()},
        "inputs": {
            "slots_Q": Q,
            "poles_2p": poles,
            "pole_pairs_p": p,
            "phases_m": m,
            "layers": layers,
            "pitch_slots": y,
            "speed_rpm": speed_rpm,
            "speed_equivalent_rpm": rnd(speed_equiv, 2),
            "f1_hz": rnd(f1_hz, 4),
            "order_limit": order_limit,
            "kw_threshold": kw_threshold,
            "max_stator_harmonics": k_limit,
            "stator_orders_source": stator_source,
            "rotor_orders_source": rotor_source,
            "mode_freqs_hz": {str(k): v for k, v in sorted(mode_freqs.items())},
        },
        "stator_harmonics": [
            {"signed_order": c["signed_order"], "order_abs": c["order_abs"], "kw": rnd(c["kw"], 6), "direction": c["direction"]}
            for c in st_list
        ],
        "rotor_harmonics": [
            {"order": nu, "frequency_factor_f1": rnd(nu / p, 6), "frequency_hz": rnd(nu / p * f1_hz, 4)}
            for nu in rotor_orders
        ],
        "force_waves": rows,
        "resonance_candidates": resonance_candidates,
        "assumptions": assumptions,
        "warnings": warnings,
        "not_evaluated": not_evaluated,
    }

    lines: List[str] = [
        "# 电机设计与分析速算：径向电磁力波阶次速查（force-wave）",
        "",
        f"> {DISCLAIMER}",
        "",
        "> **简化前提**：光滑气隙恒定磁导、铁心线性、理想正弦电流与理想磁极磁势，仅给出空间谐波相互作用的阶次/频率关系，不计算力波幅值与结构响应。",
        "",
    ]
    lines += md_inputs(
        [
            ("槽数", "Q", Q, "槽"),
            ("极数", "2p", poles, "极"),
            ("极对数", "p", p, "-"),
            ("相数", "m", m, "相"),
            ("线圈节距", "y", y, "槽"),
            ("转速", "n", fmt(speed_rpm, 2) if speed_rpm is not None else f"等效 {fmt(speed_equiv, 2)}", "rpm"),
            ("基波电频率", "f1 = p·n/60", fmt(f1_hz, 3), "Hz"),
        ]
    )
    lines += [
        "## 定子空间谐波（极对数阶次）",
        "",
        f"- 来源：{stator_source}",
        "",
        md_table(
            ["带符号阶次 μ", "阶次幅值", "绕组系数 / 相对幅值", "转向"],
            [[c["signed_order"], c["order_abs"], fmt(c["kw"], 4), c["direction"]] for c in st_list],
        ),
        "",
        "## 转子空间谐波",
        "",
        f"- 来源：{rotor_source}；转子谐波随转子同步旋转，频率 f_r = (ν/p)·f1",
        "",
        md_table(
            ["阶次 ν（极对数）", "频率系数 ×f1", "频率 Hz"],
            [[nu, fmt(nu / p, 4), fmt(nu / p * f1_hz, 3)] for nu in rotor_orders],
        ),
        "",
        "## 主要力波表",
        "",
        md_table(
            ["定子 μ", "转子 ν", "关系", "力波阶次 |μ±ν|", "频率系数 ×f1", "频率 Hz", "机械阶次 m_mech", "说明"],
            [
                [
                    r["stator_order"],
                    r["rotor_order"],
                    r["relation"],
                    r["force_order"],
                    fmt(r["freq_factor_f1"], 4),
                    fmt(r["frequency_hz"], 3),
                    r["mech_order"],
                    r["note"],
                ]
                for r in rows
            ],
        ),
        "",
        "## 可能共振的转速（基于用户给定模态频率）",
        "",
    ]
    if resonance_candidates:
        lines.append(
            md_table(
                ["模态阶次", "模态频率 Hz", "力波阶次", "机械阶次", "共振转速 rpm"],
                [
                    [
                        rc["mode_order"],
                        fmt(rc["mode_frequency_hz"], 2),
                        rc["force_order"],
                        rc["mech_order"],
                        fmt(rc["resonant_speed_rpm"], 1),
                    ]
                    for rc in resonance_candidates
                ],
            )
        )
        lines.append("")
        lines.append("- 共振转速换算：n_res = 60·f_mode / m_mech（rpm）；实际响应还取决于阻尼、模态振型与力波幅值。")
    else:
        lines.append(
            "- 未提供模态频率，故不给出共振转速；共振关系式为 n_res = 60·f_mode / m_mech（rpm）。"
            "请通过锤击/激振模态试验或有限元模态分析获得模态频率后，用 `--mode-freqs 阶次:Hz,...` 重新计算。"
        )
    lines.append("")
    lines += md_footer(result)
    return result, "\n".join(lines)


# ---------------------------------------------------------------------------
# 子命令 3：torque-ripple
# ---------------------------------------------------------------------------
def _harmonic_phase_offset(order: int, phase_index: int) -> float:
    if order % 3 == 1:
        return -phase_index * 2.0 * math.pi / 3.0
    if order % 3 == 2:
        return phase_index * 2.0 * math.pi / 3.0
    return 0.0


def _phase_wave(theta: float, phase_index: int, harmonics: List[Tuple[int, float, float]]) -> float:
    total = 0.0
    for k, amp, ph in harmonics:
        total += amp * math.cos(k * theta + ph + _harmonic_phase_offset(k, phase_index))
    return total


def _power_mean_and_coeff(
    emf_h: List[Tuple[int, float, float]],
    cur_h: List[Tuple[int, float, float]],
    n_target: Optional[int] = None,
    n_samples: int = 720,
) -> Tuple[float, Optional[complex]]:
    """三相对称瞬时功率均值与目标次数的复谐波系数（幅值=2|mean(p e^{-jnθ})|）。"""
    two_pi = 2.0 * math.pi
    mean_p = 0.0
    acc_cos = 0.0
    acc_sin = 0.0
    for i in range(n_samples):
        th = two_pi * i / n_samples
        p = 0.0
        for ph in range(3):
            p += _phase_wave(th, ph, emf_h) * _phase_wave(th, ph, cur_h)
        mean_p += p
        if n_target is not None:
            acc_cos += p * math.cos(n_target * th)
            acc_sin += p * math.sin(n_target * th)
    mean_p /= n_samples
    if n_target is None:
        return mean_p, None
    an = 2.0 * acc_cos / n_samples
    bn = 2.0 * acc_sin / n_samples
    return mean_p, complex(an, -bn)


def _ripple_components(
    emf_h: List[Tuple[int, float, float]], cur_h: List[Tuple[int, float, float]], n_samples: int = 720
) -> Tuple[float, List[Dict[str, Any]]]:
    mean_p, _ = _power_mean_and_coeff(emf_h, cur_h, None, n_samples)
    two_pi = 2.0 * math.pi
    max_ord = 36
    orders = list(range(6, max_ord + 1, 6))
    acc: Dict[int, List[float]] = {n: [0.0, 0.0] for n in orders}
    for i in range(n_samples):
        th = two_pi * i / n_samples
        p = 0.0
        for ph in range(3):
            p += _phase_wave(th, ph, emf_h) * _phase_wave(th, ph, cur_h)
        for n in orders:
            acc[n][0] += p * math.cos(n * th)
            acc[n][1] += p * math.sin(n * th)
    comps: List[Dict[str, Any]] = []
    for n in orders:
        an = 2.0 * acc[n][0] / n_samples
        bn = 2.0 * acc[n][1] / n_samples
        amp = math.hypot(an, bn)
        pct = (amp / abs(mean_p) * 100.0) if abs(mean_p) > 1e-12 else None
        comps.append({"order_electrical": n, "amplitude_pu": rnd(amp, 8), "amplitude_pct_of_mean_torque": rnd(pct, 6)})
    return mean_p, comps


def _solve_min_norm(A: List[List[float]], b: List[float]) -> Optional[List[float]]:
    # A: 2xN, 解 min ||x|| s.t. A x = b（N=4）
    if len(A) != 2 or len(b) != 2:
        return None
    n = len(A[0])
    # M = A A^T (2x2)
    m00 = sum(A[0][j] * A[0][j] for j in range(n))
    m01 = sum(A[0][j] * A[1][j] for j in range(n))
    m11 = sum(A[1][j] * A[1][j] for j in range(n))
    det = m00 * m11 - m01 * m01
    if abs(det) < 1e-18:
        return None
    inv00 = m11 / det
    inv01 = -m01 / det
    inv11 = m00 / det
    y0 = inv00 * b[0] + inv01 * b[1]
    y1 = inv01 * b[0] + inv11 * b[1]
    return [A[0][j] * y0 + A[1][j] * y1 for j in range(n)]


def cmd_torque_ripple(a: argparse.Namespace) -> Tuple[Dict[str, Any], str]:
    Q = need_int(a.slots, "--slots 槽数 Q", 2)
    poles = need_int(a.poles, "--poles 极数 2p", 2)
    if poles % 2 != 0:
        raise InputError(f"--poles 极数 2p 必须为偶数，收到 {poles}")
    p = poles // 2
    speed_rpm = opt_float(a.speed_rpm, "--speed-rpm 转速", allow_zero=False)
    f1_in = opt_float(a.f1_hz, "--f1-hz 基波电频率", allow_zero=False)
    rated_torque = opt_float(a.rated_torque_nm, "--rated-torque-nm 额定转矩", allow_zero=False)
    cogging_torque = opt_float(a.cogging_torque_nm, "--cogging-torque-nm 齿槽转矩峰峰值", allow_zero=True)

    emf_list = parse_harmonic_list(a.emf_harmonics, "--emf-harmonics")
    inj_list = parse_harmonic_list(a.inject, "--inject")
    warnings: List[str] = []
    assumptions = [
        "估算，不是有限元仿真：基于简化准静态解析模型 T(t) ∝ Σ(e_a i_a + e_b i_b + e_c i_c)，忽略电感、饱和、齿槽磁阻变化与交叉耦合",
        "三相对称、半波对称；仅考虑 6k±1 次反电势/电流谐波（如 5、7、11、13 次），3 的倍数次谐波在对称三相三线系统中抵消",
        "电流基波幅值归一化为 1（100%），反电势基波幅值归一化为 1（100%）；谐波幅值以相对基波的百分比输入",
        "相序：阶次 ν ≡ 1 (mod 3) 为正序，ν ≡ 2 (mod 3) 为负序；相位为 A 相 cos(νθ+φ) 中的 φ（°，θ 为电角度）",
        "谐波注入可自由设定幅值/相位，未检查逆变器电压余量、电流环带宽、电感限流与附加铜损温升",
        "齿槽转矩与反电势谐波转矩脉动是不同机理，按各自阶次并列给出，不直接幅值相加（相位/频率关系依具体设计而定）",
    ]
    if emf_list:
        for h in emf_list:
            if h["order"] % 3 == 0:
                warnings.append(f"反电势谐波阶次 {h['order']} 为 3 的倍数（零序），在三相对称系统中对线电压/平均转矩贡献小，模型按对称规则处理")
            if h["order"] % 6 not in (1, 5):
                warnings.append(f"反电势谐波阶次 {h['order']} 不属 6k±1 次，三相对称电流下其转矩贡献可能相互抵消，结果仅供参考")
    if not emf_list and not inj_list:
        warnings.append("未提供反电势谐波（--emf-harmonics）或注入谐波（--inject），仅输出齿槽转矩阶次与通用阶次说明")
    if inj_list:
        inj_orders = {h["order"] for h in inj_list}
        if not inj_orders.issubset({5, 7}):
            warnings.append("注入谐波阶次超出 5/7 次：本简化模型的理想注入求解仅针对 5/7 次电流对 6 次转矩脉动的抑制，其他阶次仅做时域评估")
        if emf_list:
            emf_orders = {h["order"] for h in emf_list}
            if 5 not in inj_orders and 5 in emf_orders:
                warnings.append("反电势含 5 次谐波但未注入 5 次电流，6 次转矩脉动抑制有限")
            if 7 not in inj_orders and 7 in emf_orders:
                warnings.append("反电势含 7 次谐波但未注入 7 次电流，6 次转矩脉动抑制有限")

    emf_h = [(1, 1.0, 0.0)] + [(h["order"], h["amp_pct"] / 100.0, math.radians(h["phase_deg"])) for h in emf_list]
    cur_base = [(1, 1.0, 0.0)]
    cur_inj = [(1, 1.0, 0.0)] + [(h["order"], h["amp_pct"] / 100.0, math.radians(h["phase_deg"])) for h in inj_list]

    mean_before, comps_before = _ripple_components(emf_h, cur_base)
    mean_after, comps_after = _ripple_components(emf_h, cur_inj)

    def dominant_order(comps: List[Dict[str, Any]]) -> Optional[int]:
        best = None
        best_amp = 0.0
        for c in comps:
            amp = c["amplitude_pu"] or 0.0
            if amp > best_amp + 1e-12:
                best_amp = amp
                best = c["order_electrical"]
        return best

    dom_before = dominant_order(comps_before) if emf_list else None
    dom_after = dominant_order(comps_after) if (emf_list or inj_list) else None

    def pct_of(comps: List[Dict[str, Any]], order: Optional[int]) -> Optional[float]:
        if order is None:
            return None
        for c in comps:
            if c["order_electrical"] == order:
                return c["amplitude_pct_of_mean_torque"]
        return None

    suppression: Dict[str, Any] = {}
    if dom_before is not None:
        b0 = pct_of(comps_before, dom_before) or 0.0
        a0 = pct_of(comps_after, dom_before) or 0.0
        suppression = {
            "order_electrical": dom_before,
            "before_pct": rnd(b0, 6),
            "after_pct": rnd(a0, 6),
            "suppression_pct": rnd((b0 - a0) / b0 * 100.0, 3) if b0 > 1e-12 else None,
        }

    # 高次转矩脉动阶次（由反电势谐波阶次给出，理论）
    theoretical_ripple_orders: List[Dict[str, Any]] = []
    for h in emf_list:
        k = int(h["order"])
        if k % 6 == 5:
            h_ord = k + 1
        elif k % 6 == 1:
            h_ord = k - 1
        else:
            h_ord = 6 * int(round(k / 6.0))
        theoretical_ripple_orders.append(
            {
                "emf_harmonic_order": k,
                "emf_amplitude_pct": h["amp_pct"],
                "torque_ripple_order_electrical": h_ord,
                "torque_ripple_order_mechanical": h_ord * p,
                "frequency_hz": rnd(h_ord * p * speed_rpm / 60.0, 4) if speed_rpm is not None else None,
                "note": "与基波电流相互作用产生的主要转矩脉动阶次",
            }
        )

    ideal_injection: Dict[str, Any] = {"available": False}
    if emf_list and dom_before is not None and dom_before in (6, 12):
        n_target = dom_before
        _, c0 = _power_mean_and_coeff(emf_h, cur_base, n_target)
        assert c0 is not None
        # 基函数：C5/C7 的实部/虚部（Re[C e^{jhθ}] -> 实部 cos hθ，虚部 -sin hθ = cos(hθ+90°)）
        basis_resp: List[complex] = []
        basis_specs = [
            (5, 0.0),      # Re C5 -> cos(5θ)
            (5, math.pi / 2),  # Im C5 -> -sin(5θ) = cos(5θ + 90°)
            (7, 0.0),
            (7, math.pi / 2),
        ]
        for h, ph in basis_specs:
            cur_b = [(1, 1.0, 0.0), (h, 1.0, ph)]
            _, cb = _power_mean_and_coeff(emf_h, cur_b, n_target)
            assert cb is not None
            # 注意基函数相位映射：h=5,7 时 phase_wave 对 A 相直接 cos(hθ+ph)
            basis_resp.append(cb - c0)
        A = [
            [basis_resp[j].real for j in range(4)],
            [basis_resp[j].imag for j in range(4)],
        ]
        b = [-c0.real, -c0.imag]
        x = _solve_min_norm(A, b)
        if x is not None:
            C5 = complex(x[0], x[1])
            C7 = complex(x[2], x[3])
            amp5 = abs(C5) * 100.0
            amp7 = abs(C7) * 100.0
            ph5 = math.degrees(math.atan2(C5.imag, C5.real))
            ph7 = math.degrees(math.atan2(C7.imag, C7.real))
            ideal_cur = cur_base + [
                (5, C5.real, 0.0)
            ]
            # 用 cos/sin 组合直接构造电流谐波：i_a = Re[C e^{jhθ}] = |C| cos(hθ + atan2(Im,Re))
            ideal_h = [
                (5, abs(C5), math.radians(ph5)),
                (7, abs(C7), math.radians(ph7)),
            ]
            ideal_cur = cur_base + [h for h in ideal_h if h[1] > 1e-12]
            _, comps_ideal = _ripple_components(emf_h, ideal_cur)
            res_after = pct_of(comps_ideal, n_target) or 0.0
            ideal_injection = {
                "available": True,
                "target_order_electrical": n_target,
                "method": "对 6 次（或目标次）转矩脉动谐波做线性复相量最小范数求解（5/7 次电流等权分摊）；未考虑电压/电流极限与电感",
                "order5": {"amplitude_pct_of_I1": rnd(amp5, 6), "phase_deg": rnd(ph5, 4)},
                "order7": {"amplitude_pct_of_I1": rnd(amp7, 6), "phase_deg": rnd(ph7, 4)},
                "residual_pct_after_ideal_injection": rnd(res_after, 6),
                "suppression_pct": rnd((1.0 - res_after / (pct_of(comps_before, n_target) or 1.0)) * 100.0, 3),
                "phase_convention": "注入电流在 A 相为 I_h·cos(hθ + φ)，B/C 相按正/负序移相 120°",
            }
        else:
            warnings.append("目标转矩脉动谐波无法由 5/7 次电流线性抵消（矩阵奇异），未给出理想注入参数")

    # 齿槽转矩
    g_qp = math.gcd(Q, poles)
    N_c = Q * poles // g_qp
    cogging: Dict[str, Any] = {
        "lcm_q_2p": N_c,
        "order_per_mech_rev": N_c,
        "periods_per_slot_pitch": poles // g_qp,
        "frequency_hz": rnd(N_c * speed_rpm / 60.0, 4) if speed_rpm is not None else None,
        "frequency_formula": "f_cog = LCM(Q,2p) · n / 60",
        "note": "齿槽转矩基波每机械转 LCM(Q,2p) 个周期；峰值出现在槽距数与极数的最小公倍数阶次",
    }
    if cogging_torque is not None:
        cogging["cogging_torque_pp_nm"] = cogging_torque
        if rated_torque is not None and rated_torque > 0:
            cogging["amplitude_pct_of_rated_torque"] = rnd(0.5 * cogging_torque / rated_torque * 100.0, 4)
        else:
            warnings.append("提供了 --cogging-torque-nm 但未给 --rated-torque-nm，无法换算为额定转矩百分比")

    f1_hz = None
    if speed_rpm is not None:
        f1_hz = p * speed_rpm / 60.0
    elif f1_in is not None:
        f1_hz = float(f1_in)
    if f1_hz is not None and not theoretical_ripple_orders:
        warnings.append(f"电频率 f1 = {f1_hz:.2f} Hz（未提供反电势谐波，未计算反电势引起的转矩脉动幅值）")

    def with_freq(comps: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        out = []
        for c in comps:
            n = c["order_electrical"]
            out.append(
                {
                    "order_electrical": n,
                    "order_mechanical": n * p,
                    "frequency_hz": rnd(n * f1_hz, 4) if f1_hz is not None else None,
                    "amplitude_pct_of_mean_torque": c["amplitude_pct_of_mean_torque"],
                }
            )
        return out

    result: Dict[str, Any] = {
        "schema": "motor-design-calc/torque-ripple/v1",
        "tool": TOOL_NAME,
        "version": TOOL_VERSION,
        "command": "torque-ripple",
        "disclaimer": DISCLAIMER,
        "estimation_notice": "估算，不是有限元仿真（简化解析模型）",
        "metadata": {"generated_at": now_utc()},
        "inputs": {
            "slots_Q": Q,
            "poles_2p": poles,
            "pole_pairs_p": p,
            "speed_rpm": speed_rpm,
            "f1_hz": rnd(f1_hz, 4),
            "rated_torque_nm": rated_torque,
            "cogging_torque_pp_nm": cogging_torque,
            "emf_harmonics": emf_list,
            "inject_harmonics": inj_list,
        },
        "emf_harmonics_used": [{"order": h["order"], "amp_pct": h["amp_pct"], "phase_deg": h["phase_deg"]} for h in emf_list],
        "injection_used": [{"order": h["order"], "amp_pct": h["amp_pct"], "phase_deg": h["phase_deg"]} for h in inj_list],
        "mean_torque_pu_before": rnd(mean_before, 8),
        "mean_torque_pu_after": rnd(mean_after, 8),
        "ripple_before": with_freq(comps_before) if (emf_list or inj_list) else [],
        "ripple_after": with_freq(comps_after) if (emf_list or inj_list) else [],
        "dominant_order_before": dom_before,
        "dominant_order_after": dom_after,
        "suppression": suppression,
        "ideal_injection": ideal_injection,
        "theoretical_ripple_orders": theoretical_ripple_orders,
        "cogging": cogging,
        "assumptions": assumptions,
        "warnings": warnings,
        "not_evaluated": [
            "有限元/实测转矩脉动波形与幅值（齿槽、饱和、磁极形状、斜槽、电流纹波等）",
            "电感压降、逆变器电压余量、电流环带宽与注入谐波跟踪精度",
            "注入谐波导致的附加铜损、温升与低次谐波噪声/振动",
            "齿槽转矩绝对值（仅给阶次，需有限元或实测台架）",
        ],
    }

    lines: List[str] = [
        "# 电机设计与分析速算：转矩脉动阶次与谐波注入估算（torque-ripple）",
        "",
        f"> **估算，不是有限元仿真**：{DISCLAIMER}",
        "",
    ]
    lines += md_inputs(
        [
            ("槽数", "Q", Q, "槽"),
            ("极数", "2p", poles, "极"),
            ("极对数", "p", p, "-"),
            ("转速", "n", fmt(speed_rpm, 2) if speed_rpm is not None else None, "rpm"),
            ("基波电频率", "f1", fmt(f1_hz, 3) if f1_hz is not None else None, "Hz"),
            ("额定转矩", "T_rated", fmt(rated_torque, 2) if rated_torque is not None else None, "N·m"),
            ("齿槽转矩（峰峰值）", "T_cog,pp", fmt(cogging_torque, 3) if cogging_torque is not None else None, "N·m"),
            (
                "反电势谐波",
                "E_ν % / φ",
                ", ".join(f"{h['order']}次:{h['amp_pct']}%/{h['phase_deg']}°" for h in emf_list) or "未提供",
                "% of E1 / deg",
            ),
            (
                "注入电流谐波",
                "I_ν % / φ",
                ", ".join(f"{h['order']}次:{h['amp_pct']}%/{h['phase_deg']}°" for h in inj_list) or "未注入",
                "% of I1 / deg",
            ),
        ]
    )
    lines += [
        "## 转矩脉动阶次与幅值（相对平均转矩 %）",
        "",
    ]
    if emf_list or inj_list:
        rows_tbl = []
        after_map = {c["order_electrical"]: c for c in comps_after}
        for c in comps_before:
            n = c["order_electrical"]
            a = after_map.get(n, {})
            rows_tbl.append(
                [
                    n,
                    n * p,
                    fmt(n * f1_hz, 3) if f1_hz is not None else "—",
                    fmt(c["amplitude_pct_of_mean_torque"], 4),
                    fmt(a.get("amplitude_pct_of_mean_torque"), 4),
                ]
            )
        lines.append(
            md_table(
                ["电频率阶次", "机械阶次", "频率 Hz", "注入前幅值 %", "注入后幅值 %"],
                rows_tbl,
            )
        )
        lines.append("")
        if suppression:
            lines.append(
                f"- 主导阶次 {suppression.get('order_electrical')} 次：注入前 {fmt(suppression.get('before_pct'), 4)}% → "
                f"注入后 {fmt(suppression.get('after_pct'), 4)}%，抑制率 **{fmt(suppression.get('suppression_pct'), 2)}%**（简化模型估算）"
            )
            lines.append("")
        if ideal_injection.get("available"):
            ii = ideal_injection
            lines.append("### 理想 5/7 次谐波电流注入（单位：% I1，相位按 A 相 cos(hθ+φ)）")
            lines.append("")
            lines.append(
                md_table(
                    ["谐波阶次", "理想幅值 % I1", "理想相位 °", "目标脉动阶次", "注入后残余 %", "抑制率 %"],
                    [
                        [
                            5,
                            fmt(ii["order5"]["amplitude_pct_of_I1"], 4),
                            fmt(ii["order5"]["phase_deg"], 2),
                            ii["target_order_electrical"],
                            fmt(ii["residual_pct_after_ideal_injection"], 4),
                            fmt(ii["suppression_pct"], 2),
                        ],
                        [
                            7,
                            fmt(ii["order7"]["amplitude_pct_of_I1"], 4),
                            fmt(ii["order7"]["phase_deg"], 2),
                            ii["target_order_electrical"],
                            fmt(ii["residual_pct_after_ideal_injection"], 4),
                            fmt(ii["suppression_pct"], 2),
                        ],
                    ],
                )
            )
            lines.append("")
            lines.append(f"- 该方法：{ii['method']}")
            lines.append("")
    else:
        lines.append("- 未提供反电势谐波/注入电流参数，未计算反电势谐波引起的转矩脉动幅值。")
        lines.append("")

    if theoretical_ripple_orders:
        lines.append("## 反电势谐波对应的主要转矩脉动阶次（理论）")
        lines.append("")
        lines.append(
            md_table(
                ["反电势谐波阶次", "幅值 %", "转矩脉动电阶次", "机械阶次", "频率 Hz"],
                [
                    [
                        t["emf_harmonic_order"],
                        fmt(t["emf_amplitude_pct"], 3),
                        t["torque_ripple_order_electrical"],
                        t["torque_ripple_order_mechanical"],
                        fmt(t["frequency_hz"], 3) if t["frequency_hz"] is not None else "—",
                    ]
                    for t in theoretical_ripple_orders
                ],
            )
        )
        lines.append("")

    lines += [
        "## 齿槽转矩阶次",
        "",
        md_table(
            ["指标", "数值", "说明"],
            [
                ["齿槽转矩基波阶次 LCM(Q,2p)", N_c, "每机械转周期数"],
                ["每槽距周期数 2p/gcd(Q,2p)", poles // g_qp, "-"],
                ["齿槽转矩基波频率", fmt(cogging.get("frequency_hz"), 3) if cogging.get("frequency_hz") is not None else "需 --speed-rpm", "Hz"],
                [
                    "齿槽转矩峰值 / 额定转矩",
                    (
                        f"{fmt(cogging.get('amplitude_pct_of_rated_torque'), 3)} %"
                        if cogging.get("amplitude_pct_of_rated_torque") is not None
                        else "需 --cogging-torque-nm 与 --rated-torque-nm"
                    ),
                    "按峰峰值一半除以额定转矩估算",
                ],
            ],
        ),
        "",
    ]
    lines += md_footer(result)
    return result, "\n".join(lines)


# ---------------------------------------------------------------------------
# 子命令 4：drive-matching
# ---------------------------------------------------------------------------
def cmd_drive_matching(a: argparse.Namespace) -> Tuple[Dict[str, Any], str]:
    mode = (a.mode or "auto").lower()
    if mode not in ("auto", "vehicle", "direct"):
        raise InputError("--mode 仅支持 auto、vehicle、direct")
    veh_fields = [a.mass_kg, a.wheel_radius_m, a.gear_ratio, a.speed_kmh]
    has_vehicle = all(v is not None for v in veh_fields)
    has_any_vehicle = any(v is not None for v in veh_fields)
    has_direct = a.speed_rpm is not None or a.torque_nm is not None or a.power_kw is not None
    if mode == "auto":
        if has_vehicle:
            mode = "vehicle"
        elif has_direct:
            mode = "direct"
        elif has_any_vehicle:
            missing = [n for n, v in zip(["mass-kg", "wheel-radius-m", "gear-ratio", "speed-kmh"], veh_fields) if v is None]
            raise InputError("整车工况模式缺少参数：--" + "、--".join(missing))
        else:
            raise InputError(
                "缺少工况输入：整车模式需 --mass-kg --wheel-radius-m --gear-ratio --speed-kmh；"
                "直接模式需 --speed-rpm 与 --torque-nm（或 --power-kw）"
            )
    elif mode == "vehicle":
        missing = [n for n, v in zip(["mass-kg", "wheel-radius-m", "gear-ratio", "speed-kmh"], veh_fields) if v is None]
        if missing:
            raise InputError("整车工况模式缺少参数：--" + "、--".join(missing))
    else:
        if a.speed_rpm is None:
            raise InputError("直接工况模式缺少 --speed-rpm 电机转速")
        if a.torque_nm is None and a.power_kw is None:
            raise InputError("直接工况模式需提供 --torque-nm 或 --power-kw 之一")

    warnings: List[str] = []
    not_evaluated: List[str] = []
    assumptions: List[str] = [
        "车辆纵向动力学：F = m·g·(f_r·cosα + sinα) + ½·ρ·CdA·v² + m·a（忽略旋转质量换算系数、传动损失随负载变化、轮胎滑移）",
        "电机需求：n_m = 60·v·i/(2π·r)，T_m = F·r/(i·η)，P_m = F·v/η（传动比 i = 电机转速/车轮转速；电动模式，制动能量回收未建模）",
        "若未给 --cd-a，风阻按 0 计算并提示；ρ 默认 1.225 kg/m³；坡度百分比按 tanα = 坡度%/100",
    ]
    inputs: Dict[str, Any] = {"mode": mode}

    motor_peak_t = opt_float(a.motor_peak_torque_nm, "--motor-peak-torque-nm 电机峰值转矩", allow_zero=False)
    motor_cont_t = opt_float(a.motor_continuous_torque_nm, "--motor-continuous-torque-nm 电机持续转矩", allow_zero=False)
    motor_max_n = opt_float(a.motor_max_speed_rpm, "--motor-max-speed-rpm 电机最高转速", allow_zero=False)
    motor_peak_p = opt_float(a.motor_peak_power_kw, "--motor-peak-power-kw 电机峰值功率", allow_zero=False)
    motor_base_n = opt_float(a.motor_base_speed_rpm, "--motor-base-speed-rpm 电机基速", allow_zero=False)
    p = resolve_pole_pairs(a, required=False)
    flux = opt_float(a.flux_wb, "--flux-wb 永磁磁链", allow_zero=False)
    Ld = opt_float(a.ld_h, "--ld-h d 轴电感", allow_zero=False)
    Lq = opt_float(a.lq_h, "--lq-h q 轴电感", allow_zero=False)
    Vdc = opt_float(a.dc_bus_v, "--dc-bus-v 直流母线电压", allow_zero=False)
    Rs_in = opt_float(a.rs_ohm, "--rs-ohm 相电阻", allow_zero=True) or 0.0
    Imax_in = opt_float(a.current_limit_a, "--current-limit-a 电流极限（峰值）", allow_zero=False)
    if a.rs_ohm is not None and Rs_in == 0:
        warnings.append("--rs-ohm=0：电阻压降未计入")
    elec_complete = all(v is not None for v in (p, flux, Ld, Lq, Vdc, Imax_in))

    results: Dict[str, Any] = {}

    if mode == "vehicle":
        mass = need_float(a.mass_kg, "--mass-kg 整车质量", "kg")
        r_w = need_float(a.wheel_radius_m, "--wheel-radius-m 车轮滚动半径", "m")
        gear = need_float(a.gear_ratio, "--gear-ratio 减速比", allow_zero=False)
        v_kmh = need_float(a.speed_kmh, "--speed-kmh 车速", "km/h", allow_zero=True)
        crr = 0.012 if a.crr is None else need_float(a.crr, "--crr 滚动阻力系数", allow_zero=True)
        cd_a = opt_float(a.cd_a, "--cd-a 风阻面积 Cd·A", allow_zero=True)
        rho = 1.225 if a.rho is None else need_float(a.rho, "--rho 空气密度", "kg/m³")
        eff = 0.92 if a.drivetrain_eff is None else need_float(a.drivetrain_eff, "--drivetrain-eff 传动效率", allow_zero=False)
        accel = 0.0 if a.accel_mps2 is None else need_float(a.accel_mps2, "--accel-mps2 加速度", "m/s²", allow_zero=True)
        if eff > 1.0:
            raise InputError("--drivetrain-eff 传动效率应 ≤ 1（如 0.92）")
        if cd_a is None:
            cd_a = 0.0
            warnings.append("未提供 --cd-a（Cd·A，m²），风阻按 0 计算；中高速工况会明显低估功率与转矩需求")
        if a.grade_pct is not None and a.grade_deg is not None:
            g1 = math.atan(need_float(a.grade_pct, "--grade-pct 坡度%", allow_negative=True) / 100.0)
            g2 = math.radians(need_float(a.grade_deg, "--grade-deg 坡度角", allow_negative=True))
            if abs(g1 - g2) > 0.01:
                raise InputError("--grade-pct 与 --grade-deg 同时给出但不一致，请只给一个")
            alpha = g2
        elif a.grade_pct is not None:
            alpha = math.atan(need_float(a.grade_pct, "--grade-pct 坡度%", allow_negative=True) / 100.0)
        elif a.grade_deg is not None:
            alpha = math.radians(need_float(a.grade_deg, "--grade-deg 坡度角", allow_negative=True))
        else:
            alpha = 0.0
        v = v_kmh / 3.6
        omega_m = None
        F_roll = mass * G_ACCEL * crr * math.cos(alpha)
        F_grade = mass * G_ACCEL * math.sin(alpha)
        F_aero = 0.5 * rho * cd_a * v * v
        F_acc = mass * accel
        F_total = F_roll + F_grade + F_aero + F_acc
        T_wheel = F_total * r_w
        P_wheel = F_total * v
        n_motor = v / (2.0 * math.pi * r_w) * gear * 60.0
        T_motor = T_wheel / (gear * eff)
        P_motor = P_wheel / eff
        omega_m = 2.0 * math.pi * n_motor / 60.0

        def vehicle_point_at_speed(v_kmh_x: float) -> Dict[str, float]:
            vx = v_kmh_x / 3.6
            f_r = mass * G_ACCEL * crr * math.cos(alpha)
            f_g = mass * G_ACCEL * math.sin(alpha)
            f_a = 0.5 * rho * cd_a * vx * vx
            f_t = f_r + f_g + f_a
            n_m = vx / (2.0 * math.pi * r_w) * gear * 60.0
            return {
                "speed_kmh": v_kmh_x,
                "force_n": f_t,
                "motor_speed_rpm": n_m,
                "motor_torque_nm": f_t * r_w / (gear * eff),
                "motor_power_kw": f_t * vx / eff / 1000.0,
            }

        veh_result: Dict[str, Any] = {
            "operating_point": {
                "speed_kmh": rnd(v_kmh, 3),
                "grade_pct": rnd(math.tan(alpha) * 100.0, 4) if abs(alpha) < math.pi / 2 else None,
                "grade_deg": rnd(math.degrees(alpha), 4),
                "accel_mps2": rnd(accel, 3),
                "rolling_resistance_n": rnd(F_roll, 3),
                "grade_resistance_n": rnd(F_grade, 3),
                "aero_drag_n": rnd(F_aero, 3),
                "acceleration_force_n": rnd(F_acc, 3),
                "total_force_n": rnd(F_total, 3),
                "wheel_torque_nm": rnd(T_wheel, 3),
                "motor_speed_rpm": rnd(n_motor, 2),
                "motor_torque_nm": rnd(T_motor, 3),
                "motor_power_kw": rnd(P_motor / 1000.0, 3),
                "motor_mech_power_kw": rnd(omega_m * T_motor / 1000.0, 3) if omega_m is not None else None,
            }
        }
        if F_total < 0:
            warnings.append("计算得到负的驱动力（下坡/制动工况），本工具仅按电动正向需求处理，未建模能量回收")

        margins: Dict[str, Any] = {}
        if motor_peak_t is not None:
            ratio = T_motor / motor_peak_t if motor_peak_t > 0 else None
            margins["torque_vs_peak"] = {
                "required_nm": rnd(T_motor, 3),
                "limit_nm": motor_peak_t,
                "ratio": rnd(ratio, 4),
                "ok": T_motor <= motor_peak_t + 1e-9,
            }
            if T_motor > motor_peak_t + 1e-9:
                warnings.append(
                    f"超扭风险：需求电机转矩 {T_motor:.2f} N·m 超过峰值转矩限值 {motor_peak_t:.2f} N·m（需求/峰值 = {ratio:.2f}）"
                )
        if motor_cont_t is not None:
            margins["torque_vs_continuous"] = {
                "required_nm": rnd(T_motor, 3),
                "limit_nm": motor_cont_t,
                "ratio": rnd(T_motor / motor_cont_t, 4),
                "ok": T_motor <= motor_cont_t + 1e-9,
            }
            if T_motor > motor_cont_t + 1e-9:
                warnings.append(
                    f"持续转矩不足：需求 {T_motor:.2f} N·m 超过持续转矩 {motor_cont_t:.2f} N·m，长时间运行有过热风险"
                )
        if motor_max_n is not None:
            margins["speed_vs_max"] = {
                "required_rpm": rnd(n_motor, 2),
                "limit_rpm": motor_max_n,
                "ratio": rnd(n_motor / motor_max_n, 4),
                "ok": n_motor <= motor_max_n + 1e-9,
            }
            if n_motor > motor_max_n + 1e-9:
                warnings.append(
                    f"超速风险：需求电机转速 {n_motor:.1f} rpm 超过最高转速限值 {motor_max_n:.1f} rpm"
                )
        if motor_peak_p is not None:
            p_kw = P_motor / 1000.0
            margins["power_vs_peak"] = {
                "required_kw": rnd(p_kw, 3),
                "limit_kw": motor_peak_p,
                "ratio": rnd(p_kw / motor_peak_p, 4),
                "ok": p_kw <= motor_peak_p + 1e-9,
            }
            if p_kw > motor_peak_p + 1e-9:
                warnings.append(f"功率不足风险：需求电机功率 {p_kw:.2f} kW 超过峰值功率 {motor_peak_p:.2f} kW")
        if motor_base_n is not None and n_motor > motor_base_n:
            entry: Dict[str, Any] = {
                "in_field_weakening": True,
                "motor_speed_rpm": rnd(n_motor, 2),
                "base_speed_rpm": motor_base_n,
            }
            if motor_peak_p is not None and n_motor > 0:
                omega = 2.0 * math.pi * n_motor / 60.0
                t_avail = motor_peak_p * 1000.0 / omega
                entry["approx_available_torque_nm"] = rnd(t_avail, 3)
                entry["ok"] = T_motor <= t_avail + 1e-9
                if T_motor > t_avail + 1e-9:
                    warnings.append(
                        f"弱磁区转矩不足：{n_motor:.0f} rpm 已超过基速 {motor_base_n:.0f} rpm，"
                        f"按恒功率估算可用转矩约 {t_avail:.2f} N·m < 需求 {T_motor:.2f} N·m"
                    )
            else:
                not_evaluated.append("已进入弱磁区但未给 --motor-peak-power-kw，无法估算弱磁区可用转矩")
            margins["field_weakening"] = entry
        if margins:
            veh_result["margins"] = margins
        else:
            not_evaluated.append("未提供电机转矩/转速/功率限值，未做超速/超扭/弱磁裕度校核")

        # 传动比匹配
        gear_info: Dict[str, Any] = {}
        if motor_peak_t is not None and motor_max_n is not None:
            i_min = (F_total * r_w / (eff * motor_peak_t)) if F_total > 0 else 0.0
            i_max = (motor_max_n * 2.0 * math.pi * r_w / (60.0 * v)) if v > 0 else None
            gear_info["required_ratio_interval"] = {
                "i_min_from_peak_torque": rnd(i_min, 4),
                "i_max_from_max_speed_at_current_speed": rnd(i_max, 4) if i_max is not None else None,
                "note": "i 增大提高轮端转矩但提高电机转速；i 需同时满足 T_m≤T_peak 与 n_m≤n_max",
            }
            if i_max is not None and i_min > i_max + 1e-9:
                warnings.append(
                    f"在当前车速与坡度下无单一减速比同时满足峰值转矩与最高转速：要求 i ≥ {i_min:.3f} 且 i ≤ {i_max:.3f}，超速或超扭至少其一"
                )
            if a.max_speed_kmh is not None:
                vmax = need_float(a.max_speed_kmh, "--max-speed-kmh 最高车速", "km/h", allow_zero=False)
                pt = vehicle_point_at_speed(vmax)
                i_max_v = motor_max_n * 2.0 * math.pi * r_w / (60.0 * vmax / 3.6)
                i_min_v = (pt["force_n"] * r_w / (eff * motor_peak_t)) if pt["force_n"] > 0 else 0.0
                gear_info["max_speed_check"] = {
                    "max_speed_kmh": vmax,
                    "required_force_n": rnd(pt["force_n"], 3),
                    "required_motor_torque_nm": rnd(pt["motor_torque_nm"], 3),
                    "required_motor_power_kw": rnd(pt["motor_power_kw"], 3),
                    "i_max_for_max_speed": rnd(i_max_v, 4),
                    "i_min_for_peak_torque_at_max_speed": rnd(i_min_v, 4),
                }
                if i_min_v > i_max_v + 1e-9:
                    warnings.append(
                        f"最高车速 {vmax:.1f} km/h 工况无法同时满足：需 i ≥ {i_min_v:.3f}（峰值转矩）且 i ≤ {i_max_v:.3f}（最高转速）"
                    )
            gear_info["top_speed_at_current_ratio_kmh"] = rnd(
                (motor_max_n * 2.0 * math.pi * r_w / (60.0 * gear)) * 3.6, 2
            )
        else:
            not_evaluated.append("传动比匹配需同时提供 --motor-peak-torque-nm 与 --motor-max-speed-rpm，给出后计算可行速比区间与最高车速")

        if a.gear_candidates is not None and str(a.gear_candidates).strip() != "":
            cands: List[float] = []
            for tok in str(a.gear_candidates).split(","):
                tok = tok.strip()
                if not tok:
                    continue
                try:
                    val = float(tok)
                except ValueError:
                    raise InputError(f"--gear-candidates 含非法数值：{tok!r}")
                if val <= 0:
                    raise InputError(f"--gear-candidates 减速比必须 > 0，收到 {val}")
                cands.append(val)
            if not cands:
                raise InputError("--gear-candidates 为空")
            rows_g = []
            for i_c in cands:
                n_m = v / (2.0 * math.pi * r_w) * i_c * 60.0
                t_m = T_wheel / (i_c * eff)
                p_m = P_wheel / eff / 1000.0
                row: Dict[str, Any] = {
                    "gear_ratio": rnd(i_c, 4),
                    "motor_speed_rpm": rnd(n_m, 2),
                    "motor_torque_nm": rnd(t_m, 3),
                    "motor_power_kw": rnd(p_m, 3),
                    "top_speed_at_max_motor_speed_kmh": (
                        rnd((motor_max_n * 2.0 * math.pi * r_w / (60.0 * i_c)) * 3.6, 2)
                        if motor_max_n is not None
                        else None
                    ),
                    "torque_ok": (t_m <= motor_peak_t + 1e-9) if motor_peak_t is not None else None,
                    "speed_ok": (n_m <= motor_max_n + 1e-9) if motor_max_n is not None else None,
                    "continuous_torque_ok": (t_m <= motor_cont_t + 1e-9) if motor_cont_t is not None else None,
                }
                rows_g.append(row)
            gear_info["candidates"] = rows_g
            bad = [r for r in rows_g if r["torque_ok"] is False or r["speed_ok"] is False]
            if bad:
                warnings.append(f"候选减速比中有 {len(bad)} 个不满足峰值转矩或最高转速约束，见候选表")
        if gear_info:
            veh_result["gear_matching"] = gear_info

        results = veh_result
        inputs.update(
            {
                "mass_kg": mass,
                "wheel_radius_m": r_w,
                "gear_ratio": gear,
                "speed_kmh": v_kmh,
                "grade_pct": rnd(math.tan(alpha) * 100.0, 4),
                "grade_deg": rnd(math.degrees(alpha), 4),
                "crr": crr,
                "cd_a_m2": cd_a,
                "rho_kg_m3": rho,
                "drivetrain_eff": eff,
                "accel_mps2": accel,
                "max_speed_kmh": a.max_speed_kmh,
                "motor_peak_torque_nm": motor_peak_t,
                "motor_continuous_torque_nm": motor_cont_t,
                "motor_max_speed_rpm": motor_max_n,
                "motor_peak_power_kw": motor_peak_p,
                "motor_base_speed_rpm": motor_base_n,
                "gear_candidates": a.gear_candidates,
            }
        )

    else:  # direct
        n_rpm = need_float(a.speed_rpm, "--speed-rpm 电机转速", "rpm", allow_zero=True)
        t_nm = opt_float(a.torque_nm, "--torque-nm 电机转矩", allow_zero=True)
        p_kw = opt_float(a.power_kw, "--power-kw 电机功率", allow_zero=True)
        if t_nm is None and p_kw is None:
            raise InputError("直接工况模式需提供 --torque-nm 或 --power-kw 之一")
        if t_nm is not None and p_kw is not None and n_rpm > 0:
            t_from_p = p_kw * 1000.0 / (2.0 * math.pi * n_rpm / 60.0)
            if abs(t_from_p - t_nm) / max(abs(t_from_p), 1e-9) > 0.05:
                warnings.append(
                    f"--torque-nm={t_nm} 与 --power-kw={p_kw} 换算值 {t_from_p:.3f} N·m 不一致（>5%），以 --torque-nm 为准"
                )
            t_nm = t_nm
        elif t_nm is None:
            if n_rpm <= 0:
                raise InputError("转速为 0 时无法由 --power-kw 换算转矩，请直接给 --torque-nm")
            t_nm = p_kw * 1000.0 / (2.0 * math.pi * n_rpm / 60.0)
        omega_m = 2.0 * math.pi * n_rpm / 60.0
        power_kw = (t_nm * omega_m / 1000.0) if n_rpm > 0 else 0.0
        direct_res: Dict[str, Any] = {
            "operating_point": {
                "motor_speed_rpm": rnd(n_rpm, 2),
                "motor_torque_nm": rnd(t_nm, 3),
                "motor_power_kw": rnd(power_kw, 3),
            }
        }
        margins = {}
        if motor_peak_t is not None:
            margins["torque_vs_peak"] = {
                "required_nm": rnd(t_nm, 3),
                "limit_nm": motor_peak_t,
                "ratio": rnd(t_nm / motor_peak_t, 4),
                "ok": t_nm <= motor_peak_t + 1e-9,
            }
            if t_nm > motor_peak_t + 1e-9:
                warnings.append(f"超扭风险：需求转矩 {t_nm:.2f} N·m 超过峰值转矩 {motor_peak_t:.2f} N·m")
        if motor_cont_t is not None:
            margins["torque_vs_continuous"] = {
                "required_nm": rnd(t_nm, 3),
                "limit_nm": motor_cont_t,
                "ratio": rnd(t_nm / motor_cont_t, 4),
                "ok": t_nm <= motor_cont_t + 1e-9,
            }
            if t_nm > motor_cont_t + 1e-9:
                warnings.append(f"持续转矩不足：需求 {t_nm:.2f} N·m 超过持续转矩 {motor_cont_t:.2f} N·m")
        if motor_max_n is not None:
            margins["speed_vs_max"] = {
                "required_rpm": rnd(n_rpm, 2),
                "limit_rpm": motor_max_n,
                "ratio": rnd(n_rpm / motor_max_n, 4),
                "ok": n_rpm <= motor_max_n + 1e-9,
            }
            if n_rpm > motor_max_n + 1e-9:
                warnings.append(f"超速风险：需求转速 {n_rpm:.1f} rpm 超过最高转速 {motor_max_n:.1f} rpm")
        if motor_peak_p is not None:
            margins["power_vs_peak"] = {
                "required_kw": rnd(power_kw, 3),
                "limit_kw": motor_peak_p,
                "ratio": rnd(power_kw / motor_peak_p, 4),
                "ok": power_kw <= motor_peak_p + 1e-9,
            }
            if power_kw > motor_peak_p + 1e-9:
                warnings.append(f"功率不足风险：需求功率 {power_kw:.2f} kW 超过峰值功率 {motor_peak_p:.2f} kW")
        if margins:
            direct_res["margins"] = margins
        else:
            not_evaluated.append("未提供 --motor-peak-torque-nm / --motor-max-speed-rpm 等限值，未做超速/超扭校核")

        elec: Dict[str, Any] = {}
        if p is not None and flux is not None and Ld is not None and Lq is not None:
            if Lq + 1e-15 < Ld:
                warnings.append(f"参数 Lq={Lq} < Ld={Ld} 非典型内置式永磁电机凸极关系，按通用公式处理")
            i_ch = flux / Ld if Ld > 1e-12 else None
            elec["characteristic_current_a"] = rnd(i_ch, 4)
            vmax = (Vdc / math.sqrt(3.0)) if Vdc is not None else None
            if vmax is not None:
                elec["vmax_phase_peak_v"] = rnd(vmax, 4)
                elec["vmax_assumption"] = "V_max = V_dc/√3（SVPWM 线性调制区，相电压峰值；未计调制比余量与死区压降）"
            if Imax_in is not None:
                id_m, iq_m, T_max, beta_max = mtpa_for_current(p, flux, Ld, Lq, Imax_in)
                elec["mtpa_at_current_limit"] = {
                    "current_limit_a": Imax_in,
                    "id_a": rnd(id_m, 4),
                    "iq_a": rnd(iq_m, 4),
                    "beta_deg": rnd(beta_max, 3),
                    "max_torque_nm": rnd(T_max, 4),
                    "note": "β 为电流角（自 q 轴转向 -d 轴）；表贴式 Ld≈Lq 时 β=0",
                }
                if t_nm > T_max + 1e-9:
                    warnings.append(
                        f"超扭风险：需求转矩 {t_nm:.2f} N·m 超过电流极限 {Imax_in} A 下 MTPA 最大转矩 {T_max:.2f} N·m"
                    )
                if vmax is not None:
                    omega_base = base_speed_from_idq(p, Rs_in, flux, Ld, Lq, id_m, iq_m, vmax)
                    n_base = omega_base / p * 60.0 / (2.0 * math.pi)
                    elec["base_speed"] = {
                        "omega_e_rad_s": rnd(omega_base, 4),
                        "speed_rpm": rnd(n_base, 2),
                        "torque_nm": rnd(T_max, 4),
                        "power_kw": rnd(T_max * omega_base / p / 1000.0, 3),
                        "note": "恒转矩区（MTPA 电流极限点）达到电压极限 V_max 的转速；交点以下为恒转矩区，以上进入弱磁区",
                    }
                    if n_rpm <= n_base + 1e-9:
                        elec["region"] = "恒转矩区（MTPA）" if t_nm > 0 else "空载（低于基速）"
                    else:
                        elec["region"] = "弱磁区（需负 d 轴电流，可用转矩受电压/电流极限约束）"
                    noload_base = vmax / flux / p * 60.0 / (2.0 * math.pi) if flux > 0 else None
                    elec["no_load_base_speed_rpm"] = rnd(noload_base, 2)
                    if i_ch is not None and Imax_in >= i_ch - 1e-12:
                        elec["max_speed_at_current_limit_rpm"] = None
                        elec["max_speed_note"] = (
                            f"I_max={Imax_in} A > 特征电流 I_ch=ψf/Ld={i_ch:.2f} A：理想模型下可深弱磁（速度上限受电阻/饱和/退磁限制，未评估）"
                        )
                    elif i_ch is not None:
                        denom = flux - Ld * Imax_in
                        wmax = math.sqrt(max(vmax ** 2 - (Rs_in * Imax_in) ** 2, 0.0)) / max(abs(denom), 1e-12)
                        elec["max_speed_at_current_limit_rpm"] = rnd(wmax / p * 60.0 / (2.0 * math.pi), 2)
                        elec["max_speed_note"] = "电流极限圆与电压极限椭圆在 q 轴电流为 0 处的极限转速估算（未计凸极辅助磁阻转矩）"
            if Vdc is not None:
                op = solve_operating_point(p, flux, Ld, Lq, Rs_in, t_nm, n_rpm, vmax, Imax_in)
                elec["operating_point_solution"] = {
                    "feasible": op["feasible"],
                    "field_weakening": op["field_weakening"],
                    "id_a": rnd(op["id_a"], 4),
                    "iq_a": rnd(op["iq_a"], 4),
                    "current_amplitude_a": rnd(op["current_a"], 4),
                    "current_angle_deg": rnd(op["current_angle_deg"], 3),
                    "voltage_phase_peak_v": rnd(op["voltage_v"], 4),
                    "reason": op["reason"],
                }
                if not op["feasible"]:
                    warnings.append(
                        f"工况点不可达：{n_rpm:.0f} rpm / {t_nm:.2f} N·m 在给定电压/电流极限下不可行（{op['reason']}）"
                    )
            if not elec_complete:
                not_evaluated.append(
                    "若需基速/弱磁区判定，需同时提供 --poles(或 --pole-pairs) --flux-wb --ld-h --lq-h --dc-bus-v --current-limit-a"
                )
        else:
            not_evaluated.append(
                "未提供完整电机电磁参数（--poles/--pole-pairs、--flux-wb、--ld-h、--lq-h），未做基速、弱磁区间与电压极限分析"
            )
        if elec:
            direct_res["electrical_analysis"] = elec
        results = direct_res
        inputs.update(
            {
                "speed_rpm": n_rpm,
                "torque_nm": rnd(t_nm, 3),
                "power_kw": a.power_kw,
                "poles_2p": a.poles,
                "pole_pairs_p": p,
                "flux_wb": flux,
                "ld_h": Ld,
                "lq_h": Lq,
                "rs_ohm": Rs_in,
                "dc_bus_v": Vdc,
                "current_limit_a": Imax_in,
                "motor_peak_torque_nm": motor_peak_t,
                "motor_continuous_torque_nm": motor_cont_t,
                "motor_max_speed_rpm": motor_max_n,
                "motor_peak_power_kw": motor_peak_p,
            }
        )

    result: Dict[str, Any] = {
        "schema": "motor-design-calc/drive-matching/v1",
        "tool": TOOL_NAME,
        "version": TOOL_VERSION,
        "command": "drive-matching",
        "disclaimer": DISCLAIMER,
        "metadata": {"generated_at": now_utc()},
        "inputs": inputs,
        "results": results,
        "assumptions": assumptions,
        "warnings": warnings,
        "not_evaluated": not_evaluated,
    }

    lines: List[str] = [
        f"# 电机设计与分析速算：外特性与工况匹配选型（drive-matching，{'整车工况' if mode == 'vehicle' else '直接工况'}模式）",
        "",
        f"> {DISCLAIMER}",
        "",
    ]
    if mode == "vehicle":
        op = results["operating_point"]
        lines += md_inputs(
            [
                ("整车质量", "m", fmt(a.mass_kg, 1), "kg"),
                ("车轮滚动半径", "r", fmt(a.wheel_radius_m, 4), "m"),
                ("减速比", "i", fmt(a.gear_ratio, 3), "-"),
                ("车速", "v", fmt(a.speed_kmh, 2), "km/h"),
                ("坡度", "α", f"{fmt(op['grade_pct'], 2)} % / {fmt(op['grade_deg'], 2)} °", "-"),
                ("滚动阻力系数", "f_r", fmt(a.crr if a.crr is not None else 0.012, 4), "-"),
                ("风阻面积", "Cd·A", fmt(a.cd_a if a.cd_a is not None else 0.0, 3), "m²"),
                ("传动效率", "η", fmt(a.drivetrain_eff if a.drivetrain_eff is not None else 0.92, 3), "-"),
                ("加速度", "a", fmt(op["accel_mps2"], 2), "m/s²"),
            ]
        )
        lines += [
            "## 行驶阻力与电机需求",
            "",
            md_table(
                ["项目", "数值", "单位"],
                [
                    ["滚动阻力 F_roll", fmt(op["rolling_resistance_n"], 2), "N"],
                    ["坡度阻力 F_grade", fmt(op["grade_resistance_n"], 2), "N"],
                    ["空气阻力 F_aero", fmt(op["aero_drag_n"], 2), "N"],
                    ["加速阻力 F_acc", fmt(op["acceleration_force_n"], 2), "N"],
                    ["总阻力 F_total", fmt(op["total_force_n"], 2), "N"],
                    ["车轮转矩 T_wheel", fmt(op["wheel_torque_nm"], 2), "N·m"],
                    ["电机需求转速 n_m", fmt(op["motor_speed_rpm"], 2), "rpm"],
                    ["电机需求转矩 T_m", fmt(op["motor_torque_nm"], 2), "N·m"],
                    ["电机需求功率 P_m（电侧）", fmt(op["motor_power_kw"], 3), "kW"],
                ],
            ),
            "",
        ]
        if results.get("margins"):
            lines += ["## 裕度与风险校核", ""]
            mrows = []
            m = results["margins"]
            labels = [
                ("torque_vs_peak", "需求转矩 / 峰值转矩", "required_nm", "limit_nm", "N·m"),
                ("torque_vs_continuous", "需求转矩 / 持续转矩", "required_nm", "limit_nm", "N·m"),
                ("speed_vs_max", "需求转速 / 最高转速", "required_rpm", "limit_rpm", "rpm"),
                ("power_vs_peak", "需求功率 / 峰值功率", "required_kw", "limit_kw", "kW"),
            ]
            for key, label, rk, lk, unit in labels:
                if key in m:
                    mm = m[key]
                    mrows.append([label, f"{fmt(mm[rk], 2)} / {fmt(mm[lk], 2)}", fmt(mm["ratio"], 3), mm["ok"], unit])
            if "field_weakening" in m:
                fw = m["field_weakening"]
                mrows.append(
                    [
                        "弱磁区判定",
                        f"n={fmt(fw['motor_speed_rpm'], 1)} rpm > 基速 {fmt(fw['base_speed_rpm'], 1)} rpm",
                        fmt(fw.get("approx_available_torque_nm"), 2),
                        fw.get("ok"),
                        "N·m（恒功率近似可用转矩）",
                    ]
                )
            lines += [md_table(["校核项", "需求 / 限值", "比值/估算", "是否满足", "单位"], mrows), ""]
        if results.get("gear_matching"):
            gm = results["gear_matching"]
            lines += ["## 电驱动选型与传动比匹配", ""]
            if "required_ratio_interval" in gm:
                ri = gm["required_ratio_interval"]
                lines.append(
                    f"- 当前工况可行减速比区间：i ≥ {fmt(ri['i_min_from_peak_torque'], 3)}（峰值转矩约束），"
                    f"i ≤ {fmt(ri['i_max_from_max_speed_at_current_speed'], 3)}（最高转速约束，当前车速下）"
                )
                lines.append("")
            if "max_speed_check" in gm:
                mc = gm["max_speed_check"]
                lines.append(
                    f"- 最高车速 {fmt(mc['max_speed_kmh'], 1)} km/h 工况：需求轮端力 {fmt(mc['required_force_n'], 1)} N，"
                    f"电机需求转矩 {fmt(mc['required_motor_torque_nm'], 2)} N·m、功率 {fmt(mc['required_motor_power_kw'], 2)} kW；"
                    f"i ≤ {fmt(mc['i_max_for_max_speed'], 3)}（最高转速），i ≥ {fmt(mc['i_min_for_peak_torque_at_max_speed'], 3)}（峰值转矩）"
                )
                lines.append("")
            if "top_speed_at_current_ratio_kmh" in gm:
                lines.append(
                    f"- 当前减速比下由电机最高转速决定的理论最高车速：{fmt(gm['top_speed_at_current_ratio_kmh'], 1)} km/h（未计阻力/功率限制）"
                )
                lines.append("")
            if gm.get("candidates"):
                lines += [
                    md_table(
                        ["候选减速比 i", "电机转速 rpm", "电机转矩 N·m", "电机功率 kW", "最高车速 km/h", "峰值转矩满足", "最高转速满足", "持续转矩满足"],
                        [
                            [
                                fmt(c["gear_ratio"], 3),
                                fmt(c["motor_speed_rpm"], 1),
                                fmt(c["motor_torque_nm"], 2),
                                fmt(c["motor_power_kw"], 2),
                                fmt(c["top_speed_at_max_motor_speed_kmh"], 1),
                                c["torque_ok"],
                                c["speed_ok"],
                                c["continuous_torque_ok"],
                            ]
                            for c in gm["candidates"]
                        ],
                    ),
                    "",
                ]
    else:
        op = results["operating_point"]
        lines += md_inputs(
            [
                ("电机转速", "n", fmt(op["motor_speed_rpm"], 2), "rpm"),
                ("电机转矩", "T", fmt(op["motor_torque_nm"], 3), "N·m"),
                ("电机功率", "P", fmt(op["motor_power_kw"], 3), "kW"),
            ]
        )
        lines += [
            "## 工况需求",
            "",
            md_table(
                ["指标", "数值", "单位"],
                [
                    ["电机转速", fmt(op["motor_speed_rpm"], 2), "rpm"],
                    ["电机转矩", fmt(op["motor_torque_nm"], 3), "N·m"],
                    ["电机轴功率", fmt(op["motor_power_kw"], 3), "kW"],
                ],
            ),
            "",
        ]
        if results.get("margins"):
            m = results["margins"]
            mrows = []
            for key, label, rk, lk, unit in [
                ("torque_vs_peak", "需求转矩 / 峰值转矩", "required_nm", "limit_nm", "N·m"),
                ("torque_vs_continuous", "需求转矩 / 持续转矩", "required_nm", "limit_nm", "N·m"),
                ("speed_vs_max", "需求转速 / 最高转速", "required_rpm", "limit_rpm", "rpm"),
                ("power_vs_peak", "需求功率 / 峰值功率", "required_kw", "limit_kw", "kW"),
            ]:
                if key in m:
                    mm = m[key]
                    mrows.append([label, f"{fmt(mm[rk], 2)} / {fmt(mm[lk], 2)}", fmt(mm["ratio"], 3), mm["ok"], unit])
            lines += ["## 裕度与风险校核", "", md_table(["校核项", "需求 / 限值", "比值", "是否满足", "单位"], mrows), ""]
        if results.get("electrical_analysis"):
            ea = results["electrical_analysis"]
            lines += ["## 外特性：基速、弱磁与电压极限", ""]
            erows = []
            if "vmax_phase_peak_v" in ea:
                erows.append(["电压极限 V_max（相电压峰值）", fmt(ea["vmax_phase_peak_v"], 2), "V"])
            if "characteristic_current_a" in ea:
                erows.append(["特征电流 I_ch = ψf/Ld", fmt(ea["characteristic_current_a"], 2), "A"])
            if "mtpa_at_current_limit" in ea:
                mt = ea["mtpa_at_current_limit"]
                erows += [
                    ["电流极限下 MTPA 电流角 β", fmt(mt["beta_deg"], 2), "°"],
                    ["MTPA id / iq", f"{fmt(mt['id_a'], 2)} / {fmt(mt['iq_a'], 2)}", "A（峰值）"],
                    ["电流极限下 MTPA 最大转矩", fmt(mt["max_torque_nm"], 2), "N·m"],
                ]
            if "base_speed" in ea:
                bs = ea["base_speed"]
                erows += [
                    ["基速（恒转矩/弱磁分界）", fmt(bs["speed_rpm"], 1), "rpm"],
                    ["基速点转矩 / 功率", f"{fmt(bs['torque_nm'], 2)} N·m / {fmt(bs['power_kw'], 2)} kW", "-"],
                ]
            if "no_load_base_speed_rpm" in ea:
                erows.append(["空载基速 V_max/ψf", fmt(ea["no_load_base_speed_rpm"], 1), "rpm"])
            if "max_speed_at_current_limit_rpm" in ea:
                erows.append(["电流极限下最高转速估算", fmt(ea["max_speed_at_current_limit_rpm"], 1), "rpm"])
            if "region" in ea:
                erows.append(["当前工作区", ea["region"], "-"])
            if "operating_point_solution" in ea:
                so = ea["operating_point_solution"]
                erows += [
                    ["工作点是否可达", so["feasible"], "—"],
                    ["是否需弱磁（id<0）", so["field_weakening"], "—"],
                    ["工作点 id / iq", f"{fmt(so['id_a'], 2)} / {fmt(so['iq_a'], 2)}", "A（峰值）"],
                    ["相电流幅值 / 电流角", f"{fmt(so['current_amplitude_a'], 2)} A / {fmt(so['current_angle_deg'], 2)}°", "-"],
                    ["端电压幅值（相峰值）", fmt(so["voltage_phase_peak_v"], 2), "V"],
                ]
            lines += [md_table(["项目", "数值", "单位"], erows), ""]
            if "mtpa_at_current_limit" in ea:
                lines.append(f"- β 定义：{ea['mtpa_at_current_limit']['note']}")
            if "base_speed" in ea:
                lines.append(f"- {ea['base_speed']['note']}")
            if ea.get("max_speed_note"):
                lines.append(f"- 最高转速说明：{ea['max_speed_note']}")
            if ea.get("vmax_assumption"):
                lines.append(f"- 电压极限假设：{ea['vmax_assumption']}")
            lines.append("")
    lines += md_footer(result)
    return result, "\n".join(lines)


# ---------------------------------------------------------------------------
# 子命令 5：control-init
# ---------------------------------------------------------------------------
def cmd_control_init(a: argparse.Namespace) -> Tuple[Dict[str, Any], str]:
    p = resolve_pole_pairs(a, required=True)
    assert p is not None
    Rs = need_float(a.rs_ohm, "--rs-ohm 定子相电阻", "Ω")
    Ld = need_float(a.ld_h, "--ld-h d 轴电感", "H")
    Lq = need_float(a.lq_h, "--lq-h q 轴电感", "H")
    psi = need_float(a.flux_wb, "--flux-wb 永磁体磁链", "Wb")
    Vdc = need_float(a.dc_bus_v, "--dc-bus-v 直流母线电压", "V")
    fsw = need_float(a.switching_freq_hz, "--switching-freq-hz 开关频率", "Hz")
    current_bw = opt_float(a.current_bw_hz, "--current-bw-hz 电流环带宽", allow_zero=False)
    auto_bw = current_bw is None
    if current_bw is None:
        current_bw = fsw / 20.0
    speed_bw = opt_float(a.speed_bw_hz, "--speed-bw-hz 速度环带宽", allow_zero=False)
    J = opt_float(a.inertia_kgm2, "--inertia-kgm2 转动惯量", allow_zero=False)
    B_visc = 0.0 if a.viscous_nms is None else need_float(a.viscous_nms, "--viscous-nms 粘性阻尼系数", "N·m·s/rad", allow_zero=True)
    rated_I = opt_float(a.rated_current_a, "--rated-current-a 额定/目标电流幅值", allow_zero=False)
    torque_req = opt_float(a.torque_nm, "--torque-nm 目标转矩", allow_zero=True)
    speed_rpm = opt_float(a.speed_rpm, "--speed-rpm 工作转速", allow_zero=False)
    damping = 1.0 if a.damping_ratio is None else need_float(a.damping_ratio, "--damping-ratio 速度环阻尼比", allow_zero=False)

    warnings: List[str] = []
    assumptions = [
        "电流环 PI 采用零极点对消（IMC）设计：对象 1/(L·s+R)，Kp = ω_c·L，Ki = ω_c·R（PI 形式 u = Kp·e + Ki·∫e dt）；未计数字延迟、采样保持与交叉耦合项，工程上需乘以 0.5~0.8 保守系数并留电压限幅",
        "推荐电流环带宽 f_bw,current ≤ f_sw/10~f_sw/20；速度环带宽通常取电流环的 1/5~1/10",
        "速度环按二阶闭环（阻尼比 ζ）整定：对象 Kt/(J·s+B)，Kp = (2ζ·J·ω_s − B)/Kt，Ki = J·ω_s²/Kt；Kt 表贴式取 1.5·p·ψf，内置式按 MTPA 工作点 T/I 等效",
        "MTPA：T = 1.5·p·[ψf·iq + (Ld−Lq)·id·iq]，β 为电流角（自 q 轴转向 −d 轴，id = −I·sinβ，iq = I·cosβ）；表贴式 Ld≈Lq 时 β=0",
        "电压极限椭圆取 R=0 的稳态近似：(ω·Lq·iq)² + (ω·(ψf+Ld·id))² ≤ V_max²，V_max = V_dc/√3（SVPWM 线性调制区相电压峰值）；基速计算中包含 R 压降",
        "忽略磁路饱和、交叉饱和、温度对 R/ψf 的影响、逆变器死区与调制比余量",
    ]
    not_evaluated = [
        "电流环/速度环带宽需在样机或实时仿真中按阶跃响应、超调与噪声实测微调",
        "磁饱和/交叉饱和导致的 Ld/Iq 变化与电感随电流下降（需有限元或参数辨识）",
        "弱磁深度、退磁风险（需磁钢退磁曲线与温度校核）",
        "PWM 调制策略、死区补偿、采样延迟对相位裕度的影响（需频域/仿真验证）",
    ]
    if abs(Lq - Ld) < 1e-12:
        motor_type = "表贴式（SPM，Ld≈Lq）"
    elif Lq > Ld:
        motor_type = "内置式（IPM，Lq>Ld）"
    else:
        motor_type = "非典型凸极（Lq<Ld）"
        warnings.append(f"Lq={Lq} < Ld={Ld} 非典型内置式关系，MTPA/弱磁结果按通用公式处理，请核对参数")
    if current_bw > fsw / 4.0:
        warnings.append(f"电流环带宽 {current_bw:.1f} Hz 超过开关频率 {fsw:.0f} Hz 的 1/4，离散采样/延迟将显著影响稳定性，建议 ≤ f_sw/10")
    elif current_bw > fsw / 10.0:
        warnings.append(f"电流环带宽 {current_bw:.1f} Hz 高于常用上限 f_sw/10={fsw / 10.0:.1f} Hz，请谨慎留裕度")
    if auto_bw:
        warnings.append(f"未指定 --current-bw-hz，按默认 f_sw/20 = {current_bw:.1f} Hz 计算电流环初值")
    if speed_bw is not None and speed_bw > current_bw / 3.0:
        warnings.append(f"速度环带宽 {speed_bw:.1f} Hz 相对电流环 {current_bw:.1f} Hz 偏高（建议 ≤ 电流环 1/5~1/10）")

    omega_ce = 2.0 * math.pi * current_bw
    Ts = 1.0 / fsw
    Kp_d = omega_ce * Ld
    Ki_d = omega_ce * Rs
    Kp_q = omega_ce * Lq
    Ki_q = omega_ce * Rs
    Vmax = Vdc / math.sqrt(3.0)

    current_loop = {
        "bandwidth_hz": rnd(current_bw, 3),
        "omega_c_rad_s": rnd(omega_ce, 3),
        "sampling_period_s": rnd(Ts, 8),
        "d_axis": {
            "Kp_v_per_a": rnd(Kp_d, 6),
            "Ki_v_per_a_s": rnd(Ki_d, 6),
            "Ki_discrete_per_sample": rnd(Ki_d * Ts, 8),
            "Ti_s": rnd(Ki_d / Kp_d, 8) if Kp_d > 0 else None,
            "voltage_limit_v": rnd(Vmax, 3),
        },
        "q_axis": {
            "Kp_v_per_a": rnd(Kp_q, 6),
            "Ki_v_per_a_s": rnd(Ki_q, 6),
            "Ki_discrete_per_sample": rnd(Ki_q * Ts, 8),
            "Ti_s": rnd(Ki_q / Kp_q, 8) if Kp_q > 0 else None,
            "voltage_limit_v": rnd(Vmax, 3),
        },
        "convention": "u = Kp·e + Ki·∫e dt（连续）；离散增量式每采样周期增量 Ki_discrete = Ki·Ts 乘以误差，需配反计算抗积分饱和与电压限幅",
        "plant_cancellation": "Kp = ω_c·L, Ki = ω_c·R",
    }

    # MTPA
    mtpa: Dict[str, Any] = {"motor_type": motor_type, "saliency_ratio_Lq_over_Ld": rnd(Lq / Ld, 4)}
    I_op = rated_I
    if I_op is None and torque_req is not None and torque_req > 0:
        id_t, iq_t, I_t = current_for_torque(p, psi, Ld, Lq, torque_req)
        I_op = I_t
        mtpa["current_for_requested_torque"] = {
            "torque_nm": torque_req,
            "current_amplitude_a": rnd(I_t, 4),
            "id_a": rnd(id_t, 4),
            "iq_a": rnd(iq_t, 4),
            "beta_deg": rnd(math.degrees(math.atan2(-id_t, iq_t)), 3),
        }
    if I_op is not None:
        id_m, iq_m, T_m, beta_m = mtpa_for_current(p, psi, Ld, Lq, I_op)
        mtpa["point"] = {
            "current_amplitude_a": rnd(I_op, 4),
            "beta_deg": rnd(beta_m, 3),
            "id_a": rnd(id_m, 4),
            "iq_a": rnd(iq_m, 4),
            "torque_nm": rnd(T_m, 4),
            "torque_per_amp_nm_per_a": rnd(T_m / I_op if I_op > 0 else None, 4),
            "note": "表贴式 ψf 主导时 β≈0；内置式 β>0 利用磁阻转矩 T_rel = 1.5·p·(Ld−Lq)·id·iq",
        }
        if torque_req is not None and torque_req > 0 and rated_I is not None:
            _, _, T_rated_m, _ = mtpa_for_current(p, psi, Ld, Lq, rated_I)
            if abs(T_rated_m - torque_req) / max(torque_req, 1e-9) > 0.05:
                warnings.append(
                    f"--torque-nm={torque_req} 与 --rated-current-a={rated_I} A 的 MTPA 转矩 {T_rated_m:.2f} N·m 不一致（>5%），MTPA 点按电流计算"
                )
        Kt_equiv = T_m / I_op if I_op > 0 else 1.5 * p * psi
    else:
        Kt_equiv = 1.5 * p * psi
        mtpa["point"] = None
        not_evaluated.append("未提供 --rated-current-a 或 --torque-nm，未计算具体 MTPA 工作点（仅给出电磁转矩公式与 Kt）")
    mtpa["Kt_nominal_nm_per_a_peak"] = rnd(1.5 * p * psi, 6)
    mtpa["Kt_used_for_speed_loop_nm_per_a_peak"] = rnd(Kt_equiv, 6)

    # 速度环
    speed_loop: Dict[str, Any] = {"available": False, "Kt_used_nm_per_a_peak": rnd(Kt_equiv, 6)}
    if J is not None:
        auto_sb = speed_bw is None
        if speed_bw is None:
            speed_bw = current_bw / 10.0
            warnings.append(f"未指定 --speed-bw-hz，按默认 电流环带宽/10 = {speed_bw:.2f} Hz 设计速度环")
        omega_sc = 2.0 * math.pi * speed_bw
        Kp_w = (2.0 * damping * J * omega_sc - B_visc) / Kt_equiv
        Ki_w = J * omega_sc * omega_sc / Kt_equiv
        if Kp_w < 0:
            warnings.append("按所选速度环带宽与阻尼比计算的 Kp 为负（阻尼项 2ζJω 小于 B），已取 0；请提高带宽或检查 B")
            Kp_w = 0.0
        speed_loop = {
            "available": True,
            "Kt_used_nm_per_a_peak": rnd(Kt_equiv, 6),
            "bandwidth_hz": rnd(speed_bw, 3),
            "omega_s_rad_s": rnd(omega_sc, 3),
            "damping_ratio": rnd(damping, 3),
            "inertia_kgm2": J,
            "viscous_nms": B_visc,
            "Kp_nm_per_rad_per_s": rnd(Kp_w, 6),
            "Ki_nm_per_rad": rnd(Ki_w, 6),
            "Ki_discrete_per_sample": rnd(Ki_w * Ts, 8),
            "formula": "Kp = (2ζ·J·ω_s − B)/Kt；Ki = J·ω_s²/Kt",
            "bandwidth_source": "默认 电流环带宽/10" if auto_sb else "用户指定",
        }
        if rated_I is not None:
            speed_loop["output_torque_limit_nm"] = rnd(Kt_equiv * rated_I, 4)
    else:
        not_evaluated.append("未提供 --inertia-kgm2（转动惯量），未计算速度环 PI 初值")

    # 电压极限椭圆 / 弱磁边界
    voltage_limit: Dict[str, Any] = {
        "vmax_phase_peak_v": rnd(Vmax, 4),
        "assumption": "V_max = V_dc/√3（SVPWM 线性调制区，相电压峰值）；椭圆按 R=0 近似",
    }
    I_lim = rated_I
    if I_lim is not None:
        id_lim, iq_lim, T_lim, beta_lim = mtpa_for_current(p, psi, Ld, Lq, I_lim)
        I_ch = psi / Ld
        omega_base = base_speed_from_idq(p, Rs, psi, Ld, Lq, id_lim, iq_lim, Vmax)
        n_base = omega_base / p * 60.0 / (2.0 * math.pi)
        noload_base = Vmax / psi / p * 60.0 / (2.0 * math.pi) if psi > 0 else None
        fw: Dict[str, Any] = {
            "current_limit_a": I_lim,
            "characteristic_current_a": rnd(I_ch, 4),
            "base_speed_rpm": rnd(n_base, 2),
            "base_speed_omega_e_rad_s": rnd(omega_base, 4),
            "base_speed_torque_nm": rnd(T_lim, 4),
            "base_speed_power_kw": rnd(T_lim * omega_base / p / 1000.0, 3),
            "no_load_base_speed_rpm": rnd(noload_base, 2),
            "id_at_base_speed_a": rnd(id_lim, 4),
            "iq_at_base_speed_a": rnd(iq_lim, 4),
            "beta_at_base_speed_deg": rnd(beta_lim, 3),
            "field_weakening_note": "n > 基速：MTPA 点电压超限，需注入负 id 弱磁；若 I_max > ψf/Ld（特征电流）理论上可无限弱磁（受电阻/饱和/退磁限制）",
        }
        if I_lim >= I_ch - 1e-12:
            fw["max_speed_at_current_limit_rpm"] = None
            fw["max_speed_mode"] = "I_max ≥ I_ch：理想模型下弱磁速度无硬上限（实际受电阻、饱和、退磁与电压余量限制）"
            if abs(I_lim - I_ch) <= 1e-9 * max(1.0, I_ch):
                warnings.append("电流极限等于特征电流 I_max = I_ch = ψf/Ld：弱磁理论最高转速无硬上限，估算对参数与饱和极敏感")
        else:
            denom = psi - Ld * I_lim
            wmax = math.sqrt(max(Vmax ** 2 - (Rs * I_lim) ** 2, 0.0)) / max(abs(denom), 1e-12)
            fw["max_speed_at_current_limit_rpm"] = rnd(wmax / p * 60.0 / (2.0 * math.pi), 2)
            fw["max_speed_mode"] = "I_max < I_ch：电流极限与电压极限交点给出最高转速估算（id=-I_max, iq=0）"
        voltage_limit["field_weakening"] = fw
    else:
        not_evaluated.append("未提供 --rated-current-a，未计算基速/弱磁边界与椭圆电流极限交点")

    if speed_rpm is not None:
        omega_e = 2.0 * math.pi * speed_rpm / 60.0 * p
        a_axis_d = Vmax / (omega_e * Ld) if omega_e * Ld > 0 else None
        a_axis_q = Vmax / (omega_e * Lq) if omega_e * Lq > 0 else None
        ell: Dict[str, Any] = {
            "speed_rpm": rnd(speed_rpm, 1),
            "omega_e_rad_s": rnd(omega_e, 3),
            "center_id_a": rnd(-psi / Ld, 4),
            "semi_axis_id_a": rnd(a_axis_d, 4),
            "semi_axis_iq_a": rnd(a_axis_q, 4),
            "id_range_a": [rnd(-psi / Ld - a_axis_d, 4) if a_axis_d is not None else None, rnd(-psi / Ld + a_axis_d, 4) if a_axis_d is not None else None],
            "iq_range_a": [rnd(-a_axis_q, 4) if a_axis_q is not None else None, rnd(a_axis_q, 4) if a_axis_q is not None else None],
            "equation": "(ω·Lq·iq)² + (ω·(ψf + Ld·id))² ≤ V_max²（R=0 近似）",
        }
        if I_lim is not None:
            id_lim, iq_lim, T_lim, beta_lim = mtpa_for_current(p, psi, Ld, Lq, I_lim)
            ell["mtpa_point_inside_voltage_ellipse"] = voltage_phase_peak(0.0, Ld, Lq, psi, p, speed_rpm, id_lim, iq_lim) <= Vmax + 1e-9
            op = solve_operating_point(p, psi, Ld, Lq, Rs, T_lim, speed_rpm, Vmax, I_lim)
            ell["max_torque_at_speed_nm"] = rnd(torque_from_idq(p, psi, Ld, Lq, op["id_a"], op["iq_a"]), 4) if op["feasible"] else None
            ell["feasible_operating_point"] = {
                "feasible": op["feasible"],
                "field_weakening": op["field_weakening"],
                "id_a": rnd(op["id_a"], 4),
                "iq_a": rnd(op["iq_a"], 4),
                "current_amplitude_a": rnd(op["current_a"], 4),
                "current_angle_deg": rnd(op["current_angle_deg"], 3),
                "voltage_phase_peak_v": rnd(op["voltage_v"], 4),
            }
        voltage_limit["ellipse_at_speed"] = ell
    else:
        not_evaluated.append("未提供 --speed-rpm，未计算指定转速的电压极限椭圆与该转速最大转矩")

    result: Dict[str, Any] = {
        "schema": "motor-design-calc/control-init/v1",
        "tool": TOOL_NAME,
        "version": TOOL_VERSION,
        "command": "control-init",
        "disclaimer": DISCLAIMER,
        "metadata": {"generated_at": now_utc()},
        "inputs": {
            "pole_pairs_p": p,
            "poles_2p": 2 * p,
            "rs_ohm": Rs,
            "ld_h": Ld,
            "lq_h": Lq,
            "flux_wb": psi,
            "dc_bus_v": Vdc,
            "switching_freq_hz": fsw,
            "current_bw_hz": rnd(current_bw, 3),
            "speed_bw_hz": rnd(speed_bw, 3) if speed_bw is not None else None,
            "inertia_kgm2": J,
            "viscous_nms": B_visc,
            "rated_current_a": rated_I,
            "torque_nm": torque_req,
            "speed_rpm": speed_rpm,
            "damping_ratio": damping,
        },
        "motor_type": motor_type,
        "electrical_time_constants_s": {"Td_ld_over_r": rnd(Ld / Rs, 8), "Tq_lq_over_r": rnd(Lq / Rs, 8)},
        "current_loop": current_loop,
        "speed_loop": speed_loop,
        "mtpa": mtpa,
        "voltage_limit": voltage_limit,
        "assumptions": assumptions,
        "warnings": warnings,
        "not_evaluated": not_evaluated,
    }

    lines: List[str] = [
        "# 电机设计与分析速算：控制参数初值计算（control-init）",
        "",
        f"> {DISCLAIMER}",
        "",
    ]
    lines += md_inputs(
        [
            ("极对数", "p", p, "-（极数 2p = " + str(2 * p) + "）"),
            ("定子相电阻", "Rs", fmt(Rs, 6), "Ω"),
            ("d 轴电感", "Ld", fmt(Ld, 7), "H"),
            ("q 轴电感", "Lq", fmt(Lq, 7), "H"),
            ("永磁磁链", "ψf", fmt(psi, 6), "Wb"),
            ("直流母线电压", "Vdc", fmt(Vdc, 2), "V"),
            ("开关频率", "f_sw", fmt(fsw, 1), "Hz"),
            ("电流环带宽", "f_bw,c", fmt(current_bw, 2), "Hz" + ("（默认 f_sw/20）" if auto_bw else "")),
            ("速度环带宽", "f_bw,s", fmt(speed_bw, 2) if speed_bw is not None else None, "Hz"),
            ("转动惯量", "J", fmt(J, 6) if J is not None else None, "kg·m²"),
            ("额定/目标电流幅值", "I", fmt(rated_I, 3) if rated_I is not None else None, "A（峰值）"),
        ]
    )
    cl = current_loop
    lines += [
        "## 电流环 PI 初值（零极点对消 / IMC）",
        "",
        md_table(
            ["轴", "对象", "Kp（V/A）", "Ki（V/(A·s)）", "Ki_discrete（每采样周期）", "Ti=Ki/Kp（s）", "电压限幅（V）"],
            [
                ["d 轴", f"1/(Ld·s+Rs), Ld={fmt(Ld, 7)} H", fmt(cl["d_axis"]["Kp_v_per_a"], 5), fmt(cl["d_axis"]["Ki_v_per_a_s"], 4), fmt(cl["d_axis"]["Ki_discrete_per_sample"], 8), fmt(cl["d_axis"]["Ti_s"], 7), fmt(cl["d_axis"]["voltage_limit_v"], 2)],
                ["q 轴", f"1/(Lq·s+Rs), Lq={fmt(Lq, 7)} H", fmt(cl["q_axis"]["Kp_v_per_a"], 5), fmt(cl["q_axis"]["Ki_v_per_a_s"], 4), fmt(cl["q_axis"]["Ki_discrete_per_sample"], 8), fmt(cl["q_axis"]["Ti_s"], 7), fmt(cl["q_axis"]["voltage_limit_v"], 2)],
            ],
        ),
        "",
        f"- 设计公式：{cl['plant_cancellation']}，ω_c = 2π·{fmt(current_bw, 2)} = {fmt(cl['omega_c_rad_s'], 2)} rad/s",
        f"- 约定：{cl['convention']}",
        f"- 电气时间常数：Td = Ld/Rs = {fmt(Ld / Rs * 1000.0, 4)} ms，Tq = Lq/Rs = {fmt(Lq / Rs * 1000.0, 4)} ms",
        "",
        "## 速度环 PI 初值",
        "",
    ]
    if speed_loop.get("available"):
        lines += [
            md_table(
                ["带宽 f_bw,s（Hz）", "阻尼比 ζ", "Kp（N·m/(rad/s)）", "Ki（N·m/rad）", "Ki_discrete", "Kt（N·m/A 峰值）"],
                [
                    [
                        fmt(speed_loop["bandwidth_hz"], 3),
                        fmt(speed_loop["damping_ratio"], 2),
                        fmt(speed_loop["Kp_nm_per_rad_per_s"], 5),
                        fmt(speed_loop["Ki_nm_per_rad"], 5),
                        fmt(speed_loop["Ki_discrete_per_sample"], 8),
                        fmt(speed_loop["Kt_used_nm_per_a_peak"], 4),
                    ]
                ],
            ),
            "",
            f"- 公式：{speed_loop['formula']}（Kt = {fmt(speed_loop['Kt_used_nm_per_a_peak'], 4)} N·m/A 峰值，速度环带宽来源：{speed_loop['bandwidth_source']}）",
        ]
        if "output_torque_limit_nm" in speed_loop:
            lines.append(f"- 速度环输出限幅（按额定/目标电流）：{fmt(speed_loop['output_torque_limit_nm'], 2)} N·m")
        lines.append("")
    else:
        lines += ["- 未提供转动惯量 J，未计算速度环 PI 初值。", ""]

    lines += ["## MTPA 与转矩常数", ""]
    if mtpa.get("point"):
        pt = mtpa["point"]
        lines += [
            f"- 电机类型：{motor_type}；凸极比 Lq/Ld = {fmt(mtpa['saliency_ratio_Lq_over_Ld'], 3)}",
            "",
            md_table(
                ["电流幅值 I（A 峰值）", "电流角 β（°）", "id（A）", "iq（A）", "转矩 T（N·m）", "T/I（N·m/A）"],
                [
                    [
                        fmt(pt["current_amplitude_a"], 3),
                        fmt(pt["beta_deg"], 3),
                        fmt(pt["id_a"], 3),
                        fmt(pt["iq_a"], 3),
                        fmt(pt["torque_nm"], 3),
                        fmt(pt["torque_per_amp_nm_per_a"], 4),
                    ]
                ],
            ),
            "",
            f"- {pt['note']}",
            f"- 名义转矩常数 Kt = 1.5·p·ψf = {fmt(mtpa['Kt_nominal_nm_per_a_peak'], 4)} N·m/A（峰值电流）；速度环用 Kt = {fmt(mtpa['Kt_used_for_speed_loop_nm_per_a_peak'], 4)}",
            "",
        ]
    else:
        lines += [
            f"- 电机类型：{motor_type}；凸极比 Lq/Ld = {fmt(mtpa['saliency_ratio_Lq_over_Ld'], 3)}",
            f"- 名义转矩常数 Kt = 1.5·p·ψf = {fmt(mtpa['Kt_nominal_nm_per_a_peak'], 4)} N·m/A（峰值电流）",
            "- 未提供 --rated-current-a 或 --torque-nm，未计算具体 MTPA 点。",
            "",
        ]

    vl = voltage_limit
    lines += [
        "## 电压极限椭圆与弱磁边界",
        "",
        f"- 电压极限 V_max = V_dc/√3 = {fmt(vl['vmax_phase_peak_v'], 2)} V（相电压峰值）；{vl['assumption']}",
        "",
    ]
    if "field_weakening" in vl:
        fw = vl["field_weakening"]
        lines += [
            md_table(
                ["项目", "数值", "单位 / 说明"],
                [
                    ["特征电流 I_ch = ψf/Ld", fmt(fw["characteristic_current_a"], 3), "A（峰值）"],
                    ["基速 n_base（MTPA 电流极限点）", fmt(fw["base_speed_rpm"], 1), "rpm"],
                    ["基速点转矩 / 功率", f"{fmt(fw['base_speed_torque_nm'], 2)} N·m / {fmt(fw['base_speed_power_kw'], 2)} kW", "-"],
                    ["基速点 id / iq / β", f"{fmt(fw['id_at_base_speed_a'], 2)} A / {fmt(fw['iq_at_base_speed_a'], 2)} A / {fmt(fw['beta_at_base_speed_deg'], 2)}°", "-"],
                    ["空载基速（V_max/ψf）", fmt(fw["no_load_base_speed_rpm"], 1), "rpm"],
                    [
                        "电流极限下最高转速估算",
                        fmt(fw.get("max_speed_at_current_limit_rpm"), 1) if fw.get("max_speed_at_current_limit_rpm") is not None else "无硬上限（理想模型）",
                        "rpm",
                    ],
                ],
            ),
            "",
            f"- 弱磁说明：{fw['field_weakening_note']}",
            f"- 最高转速模式：{fw['max_speed_mode']}",
            "",
        ]
    if "ellipse_at_speed" in vl:
        el = vl["ellipse_at_speed"]
        lines += [
            f"### 转速 {fmt(el['speed_rpm'], 0)} rpm（ω_e = {fmt(el['omega_e_rad_s'], 1)} rad/s）的电压极限椭圆",
            "",
            md_table(
                ["项目", "数值", "单位"],
                [
                    ["椭圆中心 id0 = −ψf/Ld", fmt(el["center_id_a"], 3), "A"],
                    ["id 半轴 V_max/(ω·Ld)", fmt(el["semi_axis_id_a"], 3), "A"],
                    ["iq 半轴 V_max/(ω·Lq)", fmt(el["semi_axis_iq_a"], 3), "A"],
                    ["id 可行范围（R=0）", f"[{fmt(el['id_range_a'][0], 2)}, {fmt(el['id_range_a'][1], 2)}]", "A"],
                    ["iq 可行范围（R=0）", f"[{fmt(el['iq_range_a'][0], 2)}, {fmt(el['iq_range_a'][1], 2)}]", "A"],
                ],
            ),
            "",
            f"- 方程：{el['equation']}",
        ]
        if "mtpa_point_inside_voltage_ellipse" in el:
            lines.append(f"- 电流极限下 MTPA 点是否位于电压椭圆内：{fmt(el['mtpa_point_inside_voltage_ellipse'])}")
            fo = el["feasible_operating_point"]
            lines.append(
                f"- 该转速下电流极限内最大转矩估算：{fmt(el['max_torque_at_speed_nm'], 2)} N·m（可行={fmt(fo['feasible'])}，弱磁={fmt(fo['field_weakening'])}，"
                f"id={fmt(fo['id_a'], 2)} A，iq={fmt(fo['iq_a'], 2)} A，|I|={fmt(fo['current_amplitude_a'], 2)} A，端电压={fmt(fo['voltage_phase_peak_v'], 2)} V）"
            )
        lines.append("")
    lines += md_footer(result)
    return result, "\n".join(lines)


# ---------------------------------------------------------------------------
# 子命令 6：loss-efficiency
# ---------------------------------------------------------------------------
def cmd_loss_efficiency(a: argparse.Namespace) -> Tuple[Dict[str, Any], str, str]:
    p = resolve_pole_pairs(a, required=True)
    assert p is not None
    Rs_ref = need_float(a.rs_ohm, "--rs-ohm 参考温度下相电阻", "Ω")
    Ld = need_float(a.ld_h, "--ld-h d 轴电感", "H")
    Lq = need_float(a.lq_h, "--lq-h q 轴电感", "H")
    psi = need_float(a.flux_wb, "--flux-wb 永磁体磁链", "Wb")
    speeds = parse_grid(a.speeds, "--speeds 转速网格（rpm）", allow_zero=True)
    torques = parse_grid(a.torques, "--torques 转矩网格（N·m）", allow_zero=True)
    temp_c = 20.0 if a.temp_c is None else need_float(a.temp_c, "--temp-c 绕组工作温度", "℃", allow_negative=True)
    ref_temp_c = 20.0 if a.ref_temp_c is None else need_float(a.ref_temp_c, "--ref-temp-c 电阻参考温度", "℃", allow_negative=True)
    alpha_cu = 0.00393 if a.alpha_cu is None else need_float(a.alpha_cu, "--alpha-cu 铜电阻温度系数", "1/K", allow_zero=True)
    Vdc = opt_float(a.dc_bus_v, "--dc-bus-v 直流母线电压", allow_zero=False)
    Imax = opt_float(a.current_limit_a, "--current-limit-a 电流极限（峰值）", allow_zero=False)
    p_fe_ref = opt_float(a.iron_loss_w, "--iron-loss-w 基准点铁损", allow_zero=True)
    ref_rpm = opt_float(a.iron_loss_ref_rpm, "--iron-loss-ref-rpm 铁损基准转速", allow_zero=False)
    eddy_frac = 0.5 if a.iron_loss_eddy_fraction is None else need_float(a.iron_loss_eddy_fraction, "--iron-loss-eddy-fraction 涡流占比", allow_zero=True)
    hyst_exp = 2.0 if a.iron_loss_hyst_exponent is None else need_float(a.iron_loss_hyst_exponent, "--iron-loss-hyst-exponent 磁滞指数", allow_zero=False)
    T_fric = 0.0 if a.friction_torque_nm is None else need_float(a.friction_torque_nm, "--friction-torque-nm 恒定摩擦转矩", "N·m", allow_zero=True)
    k_wind = 0.0 if a.windage_coeff is None else need_float(a.windage_coeff, "--windage-coeff 风阻系数", "N·m·s²", allow_zero=True)
    stray_pct = 0.0 if a.stray_loss_pct is None else need_float(a.stray_loss_pct, "--stray-loss-pct 杂散损占输出功率百分比", "%", allow_zero=True)

    if eddy_frac > 1.0:
        raise InputError("--iron-loss-eddy-fraction 涡流占比应在 0..1 之间")
    if p_fe_ref is not None and ref_rpm is None:
        raise InputError("提供 --iron-loss-w 时必须同时提供 --iron-loss-ref-rpm（铁损基准转速，rpm）")
    if ref_rpm is not None and p_fe_ref is None:
        raise InputError("提供 --iron-loss-ref-rpm 时必须同时提供 --iron-loss-w（基准点铁损，W）")

    warnings: List[str] = []
    assumptions = [
        "简化解析模型估算，不能替代实测效率 map 或有限元仿真",
        "电流/转矩关系采用线性 dq 模型 T = 1.5·p·[ψf·iq + (Ld−Lq)·id·iq]，id、iq 为电流幅值（峰值，A）；铜损 P_cu = 1.5·R(T)·(id² + iq²)",
        "控制策略：恒转矩区按 MTPA（最小电流）；给出直流母线电压时按电压极限 V_max = V_dc/√3（SVPWM 线性调制区相峰值，R 压降计入电压约束数值求解）做最小电流弱磁；给出电流极限时校核峰值电流约束",
        "铁损采用两项式基准缩放模型：P_fe = P_fe,ref·[(1−s_eddy)·(f/f_ref)·(λ/ψf)^γ + s_eddy·(f/f_ref)²·(λ/ψf)²]，λ = √[(Ld·id+ψf)² + (Lq·iq)²]，基准点取 f_ref 转速下 λ=ψf（空载），γ 默认 2（磁滞 Steinmetz 指数，教材常见 1.8~2.2）",
        "机械损 P_mech = T_fric·ω + k_wind·ω³（T_fric 恒定摩擦转矩，k_wind 风阻系数，ω 为机械角速度 rad/s）；杂散损 P_stray = 杂散损百分比 × 输出机械功率",
        "输入功率 P_in = P_out + P_cu + P_fe + P_mech + P_stray；效率 η = P_out/P_in×100%；零转矩点效率不适用（null）；仅支持电动工况（转矩 ≥ 0）",
        "忽略磁滞/涡流随负载磁密饱和的非线性、交流铜损（高频邻近效应）、温度对永磁磁链与电感的影响、PWM 谐波附加铁损",
    ]
    not_evaluated = [
        "实测效率 map / 有限元电磁-损耗联合仿真（本工具仅为估算）",
        "温度场与热限制（持续转矩、绕组温升、永磁体温度）",
        "电流/电压极限之外的控制器带宽、弱磁电流跟踪与退磁风险",
    ]
    if temp_c != ref_temp_c:
        warnings.append(
            f"绕组温度 {temp_c} ℃ ≠ 参考温度 {ref_temp_c} ℃，铜损按 R = R_ref·[1+α({temp_c}-{ref_temp_c})] 修正，α={alpha_cu}/K"
        )
    if Vdc is None:
        warnings.append("未提供 --dc-bus-v：未施加电压极限，高速弱磁工况电流与铜损会被低估，效率偏高")
        not_evaluated.append("电压极限约束（需 --dc-bus-v）")
    if Imax is None:
        warnings.append("未提供 --current-limit-a：未施加电流极限，高转矩不可达点不会被标记为不可行")
        not_evaluated.append("峰值电流约束（需 --current-limit-a）")
    if p_fe_ref is None:
        warnings.append("未提供 --iron-loss-w / --iron-loss-ref-rpm：铁损按 0 计，效率结果偏高")
    if T_fric == 0 and k_wind == 0:
        warnings.append("未提供机械损参数（--friction-torque-nm / --windage-coeff）：机械损按 0 计")
    if stray_pct == 0:
        warnings.append("未提供 --stray-loss-pct：杂散损按 0 计（工程上常取输出功率的 0.5%~1% 估算）")
    if abs(Lq - Ld) < 1e-12:
        motor_type = "spm"
    else:
        motor_type = "ipm"
        if Lq < Ld:
            warnings.append(f"Lq={Lq} < Ld={Ld} 非典型内置式凸极关系，按通用公式处理，请核对参数")

    Rs_T = Rs_ref * (1.0 + alpha_cu * (temp_c - ref_temp_c))
    if Rs_T <= 0:
        raise InputError("按温度修正后的相电阻 ≤ 0，请检查 --rs-ohm/--temp-c/--temp-c 参数")
    Vmax = (Vdc / math.sqrt(3.0)) if Vdc is not None else None
    f_ref = p * ref_rpm / 60.0 if ref_rpm is not None else None

    n_s, n_t = len(speeds), len(torques)
    eff_grid: List[List[Optional[float]]] = []
    feasible_grid: List[List[bool]] = []
    cur_grid: List[List[Optional[float]]] = []
    ang_grid: List[List[Optional[float]]] = []
    cu_grid: List[List[Optional[float]]] = []
    fe_grid: List[List[Optional[float]]] = []
    mech_grid: List[List[Optional[float]]] = []
    stray_grid: List[List[Optional[float]]] = []
    pin_grid: List[List[Optional[float]]] = []
    pout_grid: List[List[Optional[float]]] = []
    influx = 0
    reasons: List[str] = []

    for n_rpm in speeds:
        omega_m = 2.0 * math.pi * n_rpm / 60.0
        f_elec = p * n_rpm / 60.0
        row_eff: List[Optional[float]] = []
        row_feas: List[bool] = []
        row_cur: List[Optional[float]] = []
        row_ang: List[Optional[float]] = []
        row_cu: List[Optional[float]] = []
        row_fe: List[Optional[float]] = []
        row_mech: List[Optional[float]] = []
        row_stray: List[Optional[float]] = []
        row_pin: List[Optional[float]] = []
        row_pout: List[Optional[float]] = []
        for T_req in torques:
            p_mech = T_fric * omega_m + k_wind * omega_m ** 3
            if T_req == 0:
                id_, iq_, cur = 0.0, 0.0, 0.0
                lam = psi
                p_cu = 0.0
                p_out = 0.0
                if p_fe_ref is not None and f_ref is not None:
                    fr = f_elec / f_ref
                    lr = lam / psi
                    p_fe = p_fe_ref * ((1.0 - eddy_frac) * fr * (lr ** hyst_exp) + eddy_frac * fr * fr * lr * lr)
                else:
                    p_fe = 0.0
                p_stray = 0.0
                p_in = p_fe + p_mech
                row_eff.append(None)
                row_feas.append(True)
                row_cur.append(0.0)
                row_ang.append(0.0)
                row_cu.append(0.0)
                row_fe.append(rnd(p_fe, 4))
                row_mech.append(rnd(p_mech, 4))
                row_stray.append(0.0)
                row_pin.append(rnd(p_in, 4))
                row_pout.append(0.0)
                continue
            try:
                op = solve_operating_point(p, psi, Ld, Lq, Rs_T, T_req, n_rpm, Vmax, Imax)
            except InputError:
                op = {"feasible": False, "field_weakening": False, "id_a": None, "iq_a": None, "current_a": None,
                      "current_angle_deg": None, "voltage_v": None, "reason": "参数范围内无法求得工作点"}
            if not op["feasible"]:
                influx += 1
                row_eff.append(None)
                row_feas.append(False)
                row_cur.append(None)
                row_ang.append(None)
                row_cu.append(None)
                row_fe.append(None)
                row_mech.append(None)
                row_stray.append(None)
                row_pin.append(None)
                row_pout.append(None)
                if op.get("reason"):
                    reasons.append(str(op["reason"]))
                continue
            id_, iq_ = op["id_a"], op["iq_a"]
            cur = op["current_a"]
            lam = math.sqrt((Ld * id_ + psi) ** 2 + (Lq * iq_) ** 2)
            p_out = T_req * omega_m
            p_cu = 1.5 * Rs_T * (id_ * id_ + iq_ * iq_)
            if p_fe_ref is not None and f_ref is not None:
                fr = f_elec / f_ref
                lr = lam / psi
                p_fe = p_fe_ref * ((1.0 - eddy_frac) * fr * (lr ** hyst_exp) + eddy_frac * fr * fr * lr * lr)
            else:
                p_fe = 0.0
            p_stray = stray_pct / 100.0 * p_out
            p_in = p_out + p_cu + p_fe + p_mech + p_stray
            eff = (p_out / p_in * 100.0) if (p_out > 0 and p_in > 0) else None
            row_eff.append(rnd(eff, 4))
            row_feas.append(True)
            row_cur.append(rnd(cur, 4))
            row_ang.append(rnd(op["current_angle_deg"], 3))
            row_cu.append(rnd(p_cu, 4))
            row_fe.append(rnd(p_fe, 4))
            row_mech.append(rnd(p_mech, 4))
            row_stray.append(rnd(p_stray, 4))
            row_pin.append(rnd(p_in, 4))
            row_pout.append(rnd(p_out, 4))
        eff_grid.append(row_eff)
        feasible_grid.append(row_feas)
        cur_grid.append(row_cur)
        ang_grid.append(row_ang)
        cu_grid.append(row_cu)
        fe_grid.append(row_fe)
        mech_grid.append(row_mech)
        stray_grid.append(row_stray)
        pin_grid.append(row_pin)
        pout_grid.append(row_pout)

    if influx > 0:
        uniq_reasons = sorted(set(reasons))
        warnings.append(
            f"有 {influx}/{n_s * n_t} 个工况点不可达（超出电流/电压极限或参数范围），对应效率为 null、feasible=false；原因："
            + "；".join(uniq_reasons)
        )
    valid_effs = [e for row in eff_grid for e in row if e is not None]
    max_eff = max(valid_effs) if valid_effs else None

    result: Dict[str, Any] = {
        "schema": "motor-design-calc/efficiency-map/v1",
        "tool": TOOL_NAME,
        "version": TOOL_VERSION,
        "command": "loss-efficiency",
        "model": "simplified-analytical-loss-model",
        "disclaimer": "简化解析模型估算，不能替代实测效率 map 或有限元仿真。",
        "metadata": {
            "generated_at": now_utc(),
            "motor_type": motor_type,
            "grid_shape": {"speed_points": n_s, "torque_points": n_t},
            "grid_layout": "speed_rpm[i] × torque_nm[j]；所有二维网格均为 [i][j] 行优先（行=转速，列=转矩）",
        },
        "inputs": {
            "pole_pairs_p": p,
            "poles_2p": 2 * p,
            "rs_ohm_at_temp_c": rnd(Rs_T, 8),
            "rs_ref_ohm": Rs_ref,
            "ref_temp_c": ref_temp_c,
            "temp_c": temp_c,
            "alpha_cu_per_k": alpha_cu,
            "ld_h": Ld,
            "lq_h": Lq,
            "flux_wb": psi,
            "dc_bus_v": Vdc,
            "current_limit_a": Imax,
            "speeds_rpm": speeds,
            "torques_nm": torques,
            "iron_loss_ref_w": p_fe_ref,
            "iron_loss_ref_rpm": ref_rpm,
            "iron_loss_eddy_fraction": eddy_frac,
            "iron_loss_hyst_exponent": hyst_exp,
            "friction_torque_nm": T_fric,
            "windage_coeff_nm_s2": k_wind,
            "stray_loss_pct": stray_pct,
        },
        "units": {
            "speed": "rpm",
            "torque": "N*m",
            "efficiency": "%",
            "current": "A_peak",
            "angle": "deg",
            "loss": "W",
            "power": "W",
        },
        "speed_rpm": speeds,
        "torque_nm": torques,
        "efficiency_pct": eff_grid,
        "feasible": feasible_grid,
        "phase_current_a": cur_grid,
        "current_angle_deg": ang_grid,
        "losses": {
            "copper_w": cu_grid,
            "iron_w": fe_grid,
            "mechanical_w": mech_grid,
            "stray_w": stray_grid,
            "input_w": pin_grid,
            "output_w": pout_grid,
        },
        "limits": {
            "vmax_phase_peak_v": rnd(Vmax, 4) if Vmax is not None else None,
            "current_limit_a": Imax,
            "voltage_constrained": Vdc is not None,
            "current_constrained": Imax is not None,
            "infeasible_points": influx,
            "max_efficiency_pct": rnd(max_eff, 4),
        },
        "assumptions": assumptions,
        "warnings": warnings,
        "not_evaluated": not_evaluated,
    }

    # CSV
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(
        [
            "speed_rpm",
            "torque_nm",
            "feasible",
            "efficiency_pct",
            "phase_current_a",
            "current_angle_deg",
            "copper_loss_w",
            "iron_loss_w",
            "mechanical_loss_w",
            "stray_loss_w",
            "input_power_w",
            "output_power_w",
        ]
    )
    for i, n_rpm in enumerate(speeds):
        for j, T_req in enumerate(torques):
            writer.writerow(
                [
                    n_rpm,
                    T_req,
                    "true" if feasible_grid[i][j] else "false",
                    "" if eff_grid[i][j] is None else eff_grid[i][j],
                    "" if cur_grid[i][j] is None else cur_grid[i][j],
                    "" if ang_grid[i][j] is None else ang_grid[i][j],
                    "" if cu_grid[i][j] is None else cu_grid[i][j],
                    "" if fe_grid[i][j] is None else fe_grid[i][j],
                    "" if mech_grid[i][j] is None else mech_grid[i][j],
                    "" if stray_grid[i][j] is None else stray_grid[i][j],
                    "" if pin_grid[i][j] is None else pin_grid[i][j],
                    "" if pout_grid[i][j] is None else pout_grid[i][j],
                ]
            )
    csv_text = buf.getvalue()

    lines: List[str] = [
        "# 电机设计与分析速算：损耗与效率分布估算（loss-efficiency）",
        "",
        "> **简化解析模型估算，不能替代实测效率 map 或有限元仿真。**",
        "",
        f"> {DISCLAIMER}",
        "",
    ]
    lines += md_inputs(
        [
            ("极对数", "p", p, "-（极数 2p = " + str(2 * p) + "）"),
            ("相电阻（参考温度）", "Rs_ref", fmt(Rs_ref, 6), f"Ω @ {fmt(ref_temp_c, 1)} ℃"),
            ("工作温度修正后相电阻", "R(T)", fmt(Rs_T, 6), f"Ω @ {fmt(temp_c, 1)} ℃"),
            ("d 轴电感", "Ld", fmt(Ld, 7), "H"),
            ("q 轴电感", "Lq", fmt(Lq, 7), "H"),
            ("永磁磁链", "ψf", fmt(psi, 6), "Wb"),
            ("直流母线电压", "Vdc", fmt(Vdc, 2) if Vdc is not None else None, "V（V_max = Vdc/√3 = " + (fmt(Vmax, 2) if Vmax is not None else "—") + " V）"),
            ("电流极限（峰值）", "I_max", fmt(Imax, 2) if Imax is not None else None, "A"),
            ("铁损基准点", "P_fe,ref", fmt(p_fe_ref, 2) if p_fe_ref is not None else None, f"W @ {fmt(ref_rpm, 1) if ref_rpm is not None else '—'} rpm（涡流占比 {fmt(eddy_frac, 2)}，磁滞指数 {fmt(hyst_exp, 2)}）"),
            ("机械损", "T_fric / k_wind", f"{fmt(T_fric, 3)} N·m / {fmt(k_wind, 8)}", "P = T_fric·ω + k_wind·ω³"),
            ("杂散损", "k_stray", fmt(stray_pct, 3), "% of P_out"),
            ("转速网格", "n", ", ".join(str(x) for x in speeds), "rpm"),
            ("转矩网格", "T", ", ".join(str(x) for x in torques), "N·m"),
        ]
    )
    lines += [
        "## 效率表（%，行 = 转速 rpm，列 = 转矩 N·m）",
        "",
        md_table(
            ["转速 \\ 转矩"] + [str(t) for t in torques],
            [[str(speeds[i])] + [("—" if eff_grid[i][j] is None else fmt(eff_grid[i][j], 2)) for j in range(n_t)] for i in range(n_s)],
        ),
        "",
        "- “—”表示该工况点不可达（超出电流/电压极限）或零转矩点效率不适用（详见 JSON 的 efficiency_pct/feasible/losses）。",
        "",
        "## 损耗与电流明细（每个工况点）",
        "",
        md_table(
            ["转速 rpm", "转矩 N·m", "可行", "效率 %", "相电流峰值 A", "电流角 °", "铜损 W", "铁损 W", "机械损 W", "杂散损 W", "输入功率 W", "输出功率 W"],
            [
                [
                    speeds[i],
                    torques[j],
                    fmt(feasible_grid[i][j]),
                    "—" if eff_grid[i][j] is None else fmt(eff_grid[i][j], 2),
                    fmt(cur_grid[i][j], 2),
                    fmt(ang_grid[i][j], 2),
                    fmt(cu_grid[i][j], 2),
                    fmt(fe_grid[i][j], 2),
                    fmt(mech_grid[i][j], 2),
                    fmt(stray_grid[i][j], 2),
                    fmt(pin_grid[i][j], 2),
                    fmt(pout_grid[i][j], 2),
                ]
                for i in range(n_s)
                for j in range(n_t)
            ],
        ),
        "",
    ]
    if max_eff is not None:
        lines.append(f"- 网格内最高效率估算值：**{fmt(max_eff, 2)}%**（简化模型估算）")
        lines.append("")
    lines += md_footer(result)
    return result, "\n".join(lines), csv_text


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def add_output_args(p: argparse.ArgumentParser, csv_flag: bool = False) -> None:
    p.add_argument("--json", action="store_true", help="以 JSON 输出到标准输出（契约字段见 references/efficiency_map_json_contract.md）")
    p.add_argument("--out-json", metavar="PATH", help="将 JSON 结果写入文件（UTF-8）")
    p.add_argument("--out-md", metavar="PATH", help="将 Markdown 结果写入文件（UTF-8）")
    if csv_flag:
        p.add_argument("--out-csv", metavar="PATH", help="将效率网格明细写入 CSV 文件（UTF-8）")
    p.add_argument("--quiet", action="store_true", help="不向标准输出打印 Markdown（配合 --out-json/--out-md/--json 使用）")


def build_parser() -> argparse.ArgumentParser:
    parser = CnArgumentParser(
        prog="motor_calc.py",
        description="电机设计与分析速算 CLI（motor-design-calc）：6 个子命令，纯标准库，仅作简化解析模型估算，不替代有限元仿真/实测。",
    )
    parser.add_argument("--version", action="version", version=f"{TOOL_NAME} {TOOL_VERSION}")
    sub = parser.add_subparsers(dest="command", metavar="<子命令>", parser_class=CnArgumentParser)

    # 1 slot-pole-winding
    p1 = sub.add_parser("slot-pole-winding", help="极槽配合与绕组核算：q、极距、槽距角、单元电机、绕组系数、谐波、齿槽转矩阶次")
    p1.add_argument("--slots", required=True, help="定子槽数 Q（整数 ≥2）")
    p1.add_argument("--poles", required=True, help="极数 2p（偶数 ≥2）")
    p1.add_argument("--phases", help="相数 m（默认 3）")
    p1.add_argument("--layers", help="绕组层数 1 或 2（默认 2；单层按等效双层星图计算并提示）")
    p1.add_argument("--pitch", help="线圈节距 y（槽）；默认 floor(Q/(2p))")
    p1.add_argument("--max-harmonic", help="最高谐波次数（默认 25，奇次）")
    p1.add_argument("--speed-rpm", help="可选：转速 rpm，用于计算齿槽转矩基波频率")
    add_output_args(p1)

    # 2 force-wave
    p2 = sub.add_parser("force-wave", help="径向电磁力波阶次与频率速查（定/转子空间谐波相互作用）")
    p2.add_argument("--slots", required=True, help="定子槽数 Q")
    p2.add_argument("--poles", required=True, help="极数 2p（偶数）")
    p2.add_argument("--phases", help="相数 m（默认 3）")
    p2.add_argument("--layers", help="绕组层数 1 或 2（默认 2）")
    p2.add_argument("--pitch", help="线圈节距 y（槽）；默认 floor(Q/(2p))")
    p2.add_argument("--speed-rpm", help="转速 rpm（与 --f1-hz 至少给一个）")
    p2.add_argument("--f1-hz", help="基波电频率 Hz（与 --speed-rpm 至少给一个）")
    p2.add_argument("--stator-orders", help="显式定子空间阶次（极对数，带符号，正=正向/负=反向），逗号分隔；省略则按绕组星图推导")
    p2.add_argument("--rotor-orders", help="显式转子空间谐波阶次（极对数，正整数，逗号分隔；默认仅 p）")
    p2.add_argument("--order-limit", help="推导定子谐波时的最大空间阶次上限（默认 24）")
    p2.add_argument("--max-stator-harmonics", help="参与配对的定子谐波数量上限（按绕组系数取最大，默认 8）")
    p2.add_argument("--kw-threshold", help="定子推导谐波的最小绕组系数阈值（默认 0.02）")
    p2.add_argument("--mode-freqs", help="可选：模态频率 '阶次:Hz,阶次:Hz'（如 8:1200），用于换算共振转速；未给则只给阶次与频率关系")
    add_output_args(p2)

    # 3 torque-ripple
    p3 = sub.add_parser("torque-ripple", help="转矩脉动阶次与 5/7 次谐波电流注入估算（估算，不是有限元仿真）")
    p3.add_argument("--slots", required=True, help="定子槽数 Q（用于齿槽转矩阶次）")
    p3.add_argument("--poles", required=True, help="极数 2p（偶数）")
    p3.add_argument("--speed-rpm", help="转速 rpm（与 --f1-hz 至少一个用于把阶次换算为 Hz，可都不给则只给阶次）")
    p3.add_argument("--f1-hz", help="基波电频率 Hz")
    p3.add_argument("--rated-torque-nm", help="额定转矩 N·m（用于齿槽转矩百分比换算）")
    p3.add_argument("--cogging-torque-nm", help="齿槽转矩峰峰值 N·m（用于估算占额定转矩百分比）")
    p3.add_argument("--emf-harmonics", help="反电势谐波（相对基波百分比）：'阶次:幅值%%[:相位deg],...'，如 '5:2,7:1'")
    p3.add_argument("--inject", help="注入谐波电流（相对基波百分比）：'阶次:幅值%%[:相位deg],...'，如 '5:2:0,7:1:0'")
    add_output_args(p3)

    # 4 drive-matching
    p4 = sub.add_parser("drive-matching", help="电机外特性与工况匹配选型：整车工况/直接转速-转矩需求、基速、弱磁、传动比匹配与超速超扭提示")
    p4.add_argument("--mode", choices=["auto", "vehicle", "direct"], default="auto", help="工况模式（默认 auto：给了整车参数走 vehicle，否则 direct）")
    p4.add_argument("--mass-kg", help="整车质量 kg")
    p4.add_argument("--wheel-radius-m", help="车轮滚动半径 m")
    p4.add_argument("--gear-ratio", help="减速比 i（电机转速/车轮转速）")
    p4.add_argument("--speed-kmh", help="车速 km/h")
    p4.add_argument("--grade-pct", help="坡度 %%（tanα×100，上坡为正）")
    p4.add_argument("--grade-deg", help="坡度角 °（上坡为正）")
    p4.add_argument("--crr", help="滚动阻力系数（默认 0.012）")
    p4.add_argument("--cd-a", help="风阻面积 Cd·A，m²（未给按 0 并提示）")
    p4.add_argument("--rho", help="空气密度 kg/m³（默认 1.225）")
    p4.add_argument("--drivetrain-eff", help="传动效率（默认 0.92）")
    p4.add_argument("--accel-mps2", help="加速度 m/s²（默认 0）")
    p4.add_argument("--max-speed-kmh", help="可选：最高车速 km/h（用于传动比区间校核）")
    p4.add_argument("--gear-candidates", help="可选：候选减速比列表，逗号分隔（如 8,9,10,11）")
    p4.add_argument("--speed-rpm", help="直接模式：电机转速 rpm")
    p4.add_argument("--torque-nm", help="直接模式：电机转矩 N·m")
    p4.add_argument("--power-kw", help="直接模式：电机功率 kW（无 --torque-nm 时用于换算）")
    p4.add_argument("--poles", help="电机极数 2p（电参数分析用）")
    p4.add_argument("--pole-pairs", help="电机极对数 p（与 --poles 二选一）")
    p4.add_argument("--flux-wb", help="永磁磁链 Wb")
    p4.add_argument("--ld-h", help="d 轴电感 H")
    p4.add_argument("--lq-h", help="q 轴电感 H")
    p4.add_argument("--rs-ohm", help="定子相电阻 Ω（默认 0）")
    p4.add_argument("--dc-bus-v", help="直流母线电压 V（V_max = Vdc/√3）")
    p4.add_argument("--current-limit-a", help="电流极限（峰值）A")
    p4.add_argument("--motor-peak-torque-nm", help="电机峰值转矩限值 N·m")
    p4.add_argument("--motor-continuous-torque-nm", help="电机持续转矩限值 N·m")
    p4.add_argument("--motor-max-speed-rpm", help="电机最高转速限值 rpm")
    p4.add_argument("--motor-peak-power-kw", help="电机峰值功率限值 kW")
    p4.add_argument("--motor-base-speed-rpm", help="电机基速 rpm（用于弱磁区判定）")
    add_output_args(p4)

    # 5 control-init
    p5 = sub.add_parser("control-init", help="控制参数初值：电流环/速度环 PI、MTPA 角、电压极限椭圆、弱磁边界")
    p5.add_argument("--pole-pairs", help="极对数 p")
    p5.add_argument("--poles", help="极数 2p（与 --pole-pairs 二选一）")
    p5.add_argument("--rs-ohm", required=True, help="定子相电阻 Ω")
    p5.add_argument("--ld-h", required=True, help="d 轴电感 H")
    p5.add_argument("--lq-h", required=True, help="q 轴电感 H")
    p5.add_argument("--flux-wb", required=True, help="永磁体磁链 Wb")
    p5.add_argument("--dc-bus-v", required=True, help="直流母线电压 V")
    p5.add_argument("--switching-freq-hz", required=True, help="开关频率 Hz")
    p5.add_argument("--current-bw-hz", help="电流环目标带宽 Hz（默认 f_sw/20）")
    p5.add_argument("--speed-bw-hz", help="速度环目标带宽 Hz（给惯量时默认 电流环/10）")
    p5.add_argument("--inertia-kgm2", help="转动惯量 kg·m²（给定时计算速度环 PI）")
    p5.add_argument("--viscous-nms", help="粘性阻尼系数 N·m·s/rad（默认 0）")
    p5.add_argument("--damping-ratio", help="速度环阻尼比（默认 1.0）")
    p5.add_argument("--rated-current-a", help="额定/目标电流幅值（峰值）A，用于 MTPA 与弱磁边界")
    p5.add_argument("--torque-nm", help="目标转矩 N·m（未给电流时用于反推 MTPA 电流）")
    p5.add_argument("--speed-rpm", help="工作转速 rpm（用于电压极限椭圆与当前转速最大转矩）")
    add_output_args(p5)

    # 6 loss-efficiency
    p6 = sub.add_parser("loss-efficiency", help="损耗与效率分布估算：转速-转矩网格，输出 Markdown/CSV/JSON（简化解析模型）")
    p6.add_argument("--pole-pairs", help="极对数 p")
    p6.add_argument("--poles", help="极数 2p（与 --pole-pairs 二选一）")
    p6.add_argument("--rs-ohm", required=True, help="参考温度下相电阻 Ω")
    p6.add_argument("--ld-h", required=True, help="d 轴电感 H")
    p6.add_argument("--lq-h", required=True, help="q 轴电感 H")
    p6.add_argument("--flux-wb", required=True, help="永磁磁链 Wb")
    p6.add_argument("--speeds", required=True, help="转速网格 rpm：逗号列表或 起:止:步长（如 0:6000:1000）")
    p6.add_argument("--torques", required=True, help="转矩网格 N·m：逗号列表或 起:止:步长（如 0,25,50,100）")
    p6.add_argument("--dc-bus-v", help="直流母线电压 V（给定时施加电压极限 V_max=Vdc/√3 并启用弱磁）")
    p6.add_argument("--current-limit-a", help="电流极限（峰值）A（给定时校核电流约束）")
    p6.add_argument("--temp-c", help="绕组工作温度 ℃（默认 20）")
    p6.add_argument("--ref-temp-c", help="电阻参考温度 ℃（默认 20）")
    p6.add_argument("--alpha-cu", help="铜电阻温度系数 1/K（默认 0.00393）")
    p6.add_argument("--iron-loss-w", help="铁损基准点损耗 W（与 --iron-loss-ref-rpm 配套，基准点取 λ=ψf）")
    p6.add_argument("--iron-loss-ref-rpm", help="铁损基准点转速 rpm")
    p6.add_argument("--iron-loss-eddy-fraction", help="铁损中涡流损耗占比 0..1（默认 0.5）")
    p6.add_argument("--iron-loss-hyst-exponent", help="磁滞损耗磁密指数 γ（默认 2.0，教材常见 1.8~2.2）")
    p6.add_argument("--friction-torque-nm", help="恒定摩擦转矩 N·m（默认 0）")
    p6.add_argument("--windage-coeff", help="风阻系数 N·m·s²，P_wind = k·ω³（默认 0）")
    p6.add_argument("--stray-loss-pct", help="杂散损占输出功率百分比 %%（默认 0）")
    add_output_args(p6, csv_flag=True)
    return parser


DISPATCH = {
    "slot-pole-winding": cmd_slot_pole_winding,
    "force-wave": cmd_force_wave,
    "torque-ripple": cmd_torque_ripple,
    "drive-matching": cmd_drive_matching,
    "control-init": cmd_control_init,
}


def write_text(path_str: str, text: str) -> None:
    p = Path(path_str)
    if p.parent and not p.parent.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def main(argv: Optional[List[str]] = None) -> int:
    enable_utf8_stdio()
    parser = build_parser()
    if argv is None and len(sys.argv) == 1:
        parser.print_help()
        return EXIT_OK
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        parser.print_help()
        return EXIT_OK
    try:
        if args.command == "loss-efficiency":
            result, md_text, csv_text = cmd_loss_efficiency(args)
        else:
            result, md_text = DISPATCH[args.command](args)
            csv_text = None
    except InputError as exc:
        print(f"输入错误：{exc}", file=sys.stderr)
        return EXIT_INPUT
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print(f"运行时错误：{exc.__class__.__name__}: {exc}", file=sys.stderr)
        return EXIT_RUNTIME

    try:
        if getattr(args, "out_json", None):
            write_text(args.out_json, json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        if getattr(args, "out_md", None):
            write_text(args.out_md, md_text.rstrip() + "\n")
        if getattr(args, "out_csv", None) and csv_text is not None:
            write_text(args.out_csv, csv_text)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif not args.quiet:
            print(md_text)
    except OSError as exc:
        print(f"写入错误：{exc.__class__.__name__}: {exc}", file=sys.stderr)
        return EXIT_RUNTIME
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
