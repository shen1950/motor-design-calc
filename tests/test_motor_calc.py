#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""motor-design-calc 标准库 unittest 测试。

运行：在 Skill 目录执行 `python3 -m unittest discover -s tests -v`（Windows 用 `py -3`）。
"""
from __future__ import annotations

import csv
import io
import json
import math
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = SKILL_DIR / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import motor_calc as mc  # noqa: E402


def run_cli(args):
    out_buf, err_buf = io.StringIO(), io.StringIO()
    with redirect_stdout(out_buf), redirect_stderr(err_buf):
        try:
            code = mc.main(args)
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 1
    return code, out_buf.getvalue(), err_buf.getvalue()


def run_json(args):
    code, out, err = run_cli(list(args) + ["--json"])
    if code != 0:
        raise AssertionError(f"CLI 退出码 {code}，stderr={err}")
    return json.loads(out)


def common_keys(testcase, data, command):
    for key in ("schema", "tool", "version", "command", "disclaimer", "metadata", "inputs", "assumptions", "warnings", "not_evaluated"):
        testcase.assertIn(key, data, f"缺少公共字段 {key}")
    testcase.assertEqual(data["tool"], "motor-design-calc")
    testcase.assertEqual(data["command"], command)
    testcase.assertTrue(data["disclaimer"])
    testcase.assertTrue(data["assumptions"])
    testcase.assertIsInstance(data["warnings"], list)
    testcase.assertIsInstance(data["not_evaluated"], list)


class TestSlotPoleWinding(unittest.TestCase):
    def test_48s8p_integer_slot(self):
        d = run_json(["slot-pole-winding", "--slots", "48", "--poles", "8"])
        common_keys(self, d, "slot-pole-winding")
        self.assertEqual(d["schema"], "motor-design-calc/slot-pole-winding/v1")
        self.assertEqual(d["q"]["value"], 2.0)
        self.assertEqual(d["q"]["type"], "整数槽")
        self.assertEqual(d["q"]["display"], "2")
        self.assertIsNone(d["q"]["denominator"])
        self.assertEqual(d["pole_pairs"], 4)
        self.assertAlmostEqual(d["pole_pitch_slots"], 6.0)
        self.assertAlmostEqual(d["slot_angle_electrical_deg"], 30.0)
        um = d["unit_machine"]
        self.assertEqual(um["t_gcd_Q_p"], 4)
        self.assertEqual(um["slots"], 12)
        self.assertEqual(um["pole_pairs"], 1)
        self.assertEqual(um["poles"], 2)
        wf = d["winding_factors"]["fundamental"]
        self.assertAlmostEqual(wf["kw"], 0.965926, places=5)
        self.assertAlmostEqual(wf["kd"], 0.965926, places=5)
        self.assertAlmostEqual(wf["kp"], 1.0, places=6)
        self.assertEqual(d["coil_pitch_slots"], 6)
        self.assertTrue(d["coil_pitch_is_full"])
        cog = d["cogging_torque"]
        self.assertEqual(cog["lcm_q_2p"], 48)
        self.assertEqual(cog["periods_per_slot_pitch"], 1)
        self.assertNotIn("frequency_hz", cog)
        tooth = d["tooth_harmonics"]
        self.assertTrue(tooth["q_over_p_is_integer"])
        orders = {o["order"]: o["kw"] for o in tooth["orders"]}
        self.assertIn(11, orders)
        self.assertIn(13, orders)
        self.assertAlmostEqual(orders[11], 0.965926, places=5)
        # 奇次谐波表：5/7 次短距+分布削弱
        hmap = {h["order"]: h["kw"] for h in d["harmonics"]}
        self.assertAlmostEqual(hmap[1], 0.965926, places=5)
        self.assertAlmostEqual(hmap[5], 0.258819, places=4)
        self.assertAlmostEqual(hmap[7], 0.258819, places=4)
        self.assertTrue(all(h["order"] % 2 == 1 for h in d["harmonics"]))

    def test_12s10p_fractional_slot(self):
        d = run_json(["slot-pole-winding", "--slots", "12", "--poles", "10"])
        self.assertEqual(d["q"]["type"], "分数槽")
        self.assertEqual(d["q"]["fraction"], "2/5")
        self.assertEqual(d["q"]["display"], "0+2/5")
        self.assertEqual(d["q"]["integer_part"], 0)
        self.assertEqual(d["q"]["remainder"], 2)
        self.assertEqual(d["q"]["denominator"], 5)
        wf = d["winding_factors"]["fundamental"]
        self.assertAlmostEqual(wf["kw"], 0.933013, places=5)
        self.assertAlmostEqual(wf["kp"], 0.965926, places=5)
        self.assertAlmostEqual(wf["kd"], 0.965926, places=5)
        self.assertEqual(d["coil_pitch_slots"], 1)
        self.assertEqual(d["unit_machine"]["t_gcd_Q_p"], 1)
        self.assertEqual(d["cogging_torque"]["lcm_q_2p"], 60)
        self.assertEqual(d["cogging_torque"]["periods_per_slot_pitch"], 5)
        self.assertFalse(d["tooth_harmonics"]["q_over_p_is_integer"])
        self.assertEqual(d["tooth_harmonics"]["orders"], [])
        self.assertTrue(any("分数槽" in w for w in d["warnings"]))

    def test_9s8p_fractional_slot_kw(self):
        d = run_json(["slot-pole-winding", "--slots", "9", "--poles", "8"])
        self.assertEqual(d["q"]["type"], "分数槽")
        self.assertEqual(d["q"]["fraction"], "3/8")
        wf = d["winding_factors"]["fundamental"]
        self.assertAlmostEqual(wf["kw"], 0.945214, places=5)
        self.assertAlmostEqual(wf["kp"], math.sin(math.radians(80.0)), places=5)
        self.assertAlmostEqual(wf["kd"], wf["kw"] / wf["kp"], places=5)

    def test_short_pitch_and_speed(self):
        d = run_json(["slot-pole-winding", "--slots", "48", "--poles", "8", "--pitch", "5", "--speed-rpm", "3000"])
        wf = d["winding_factors"]["fundamental"]
        self.assertEqual(d["coil_pitch_slots"], 5)
        self.assertFalse(d["coil_pitch_is_full"])
        expected_kp = math.sin(5 * math.pi * 4 / 48)
        self.assertAlmostEqual(wf["kp"], expected_kp, places=5)
        self.assertAlmostEqual(wf["kw"], wf["kd"] * wf["kp"], places=5)
        self.assertLess(wf["kw"], 0.965926)
        self.assertAlmostEqual(d["cogging_torque"]["frequency_hz"], 48 * 3000 / 60.0, places=3)

    def test_invalid_inputs_exit_2(self):
        code, _out, err = run_cli(["slot-pole-winding", "--slots", "47", "--poles", "8"])
        self.assertEqual(code, 2)
        self.assertIn("输入错误", err)
        code, _out, err = run_cli(["slot-pole-winding", "--slots", "48", "--poles", "7"])
        self.assertEqual(code, 2)
        self.assertIn("偶数", err)
        code, _out, err = run_cli(["slot-pole-winding", "--slots", "48", "--poles", "8", "--layers", "3"])
        self.assertEqual(code, 2)
        self.assertIn("输入错误", err)
        code, _out, err = run_cli(["slot-pole-winding", "--slots", "48"])
        self.assertEqual(code, 2)
        self.assertIn("参数错误", err)

    def test_markdown_default_output(self):
        code, out, err = run_cli(["slot-pole-winding", "--slots", "48", "--poles", "8"])
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn("# 电机设计与分析速算：极槽配合与绕组核算", out)
        self.assertIn("0.9659", out)
        self.assertIn("免责声明", out)


class TestForceWave(unittest.TestCase):
    def test_48s8p_main_force_waves(self):
        d = run_json(["force-wave", "--slots", "48", "--poles", "8", "--speed-rpm", "3000"])
        common_keys(self, d, "force-wave")
        st = {c["signed_order"]: c["kw"] for c in d["stator_harmonics"]}
        self.assertIn(4, st)
        self.assertIn(-20, st)
        self.assertAlmostEqual(st[4], 0.965926, places=5)
        self.assertAlmostEqual(st[-20], 0.258819, places=4)
        rows = d["force_waves"]
        keyed = {(r["stator_order"], r["rotor_order"], r["force_order"], r["freq_factor_f1"]): r for r in rows}
        self.assertIn((4, 4, 0, 0.0), keyed)
        self.assertIn((4, 4, 8, 2.0), keyed)
        self.assertIn((-20, 4, 16, 2.0), keyed)
        self.assertIn((-20, 4, 24, 0.0), keyed)
        r8 = keyed[(4, 4, 8, 2.0)]
        # f1 = p*n/60 = 4*3000/60 = 200 Hz -> 2f1 = 400 Hz
        self.assertAlmostEqual(d["inputs"]["f1_hz"], 200.0, places=3)
        self.assertAlmostEqual(r8["frequency_hz"], 400.0, places=3)
        self.assertEqual(r8["mech_order"], 8)
        # 零阶力波提示呼吸模态
        self.assertTrue(any("呼吸" in r["note"] for r in rows if r["force_order"] == 0))
        # 未给模态频率 -> 不给出共振转速候选 + 警告提示
        self.assertEqual(d["resonance_candidates"], [])
        self.assertTrue(any("模态" in w for w in d["warnings"]))

    def test_resonance_speeds_with_mode_freqs(self):
        d = run_json([
            "force-wave", "--slots", "48", "--poles", "8", "--speed-rpm", "3000",
            "--mode-freqs", "8:1200,16:1800",
        ])
        rc = d["resonance_candidates"]
        by_mode = {r["mode_order"]: r for r in rc}
        self.assertIn(8, by_mode)
        self.assertAlmostEqual(by_mode[8]["resonant_speed_rpm"], 60 * 1200 / 8, places=1)
        self.assertIn(16, by_mode)
        self.assertAlmostEqual(by_mode[16]["resonant_speed_rpm"], 60 * 1800 / 8, places=1)

    def test_12s10p_stator_harmonics_and_f1_only(self):
        d = run_json(["force-wave", "--slots", "12", "--poles", "10", "--f1-hz", "250"])
        st = {c["signed_order"]: c["kw"] for c in d["stator_harmonics"]}
        self.assertIn(5, st)
        self.assertIn(-7, st)
        self.assertAlmostEqual(st[5], 0.933013, places=5)
        self.assertAlmostEqual(st[-7], 0.933013, places=5)
        # 12 槽 10 极正常工作谐波 5 阶（正向）
        self.assertAlmostEqual(d["inputs"]["f1_hz"], 250.0, places=3)
        freqs = {r["frequency_hz"] for r in d["force_waves"]}
        self.assertTrue(all(abs(f - 0.0) < 1e-6 or abs(f - 500.0) < 1e-6 for f in freqs))
        self.assertTrue(any("等效转速" in w for w in d["warnings"]))

    def test_explicit_orders(self):
        d = run_json([
            "force-wave", "--slots", "12", "--poles", "10", "--speed-rpm", "1500",
            "--stator-orders", "5,-7", "--rotor-orders", "5",
        ])
        self.assertEqual({c["signed_order"] for c in d["stator_harmonics"]}, {5, -7})
        self.assertEqual(d["rotor_harmonics"][0]["order"], 5)
        orders = {(r["stator_order"], r["force_order"]) for r in d["force_waves"]}
        self.assertIn((5, 0), orders)
        self.assertIn((5, 10), orders)
        self.assertIn((-7, 2), orders)
        self.assertIn((-7, 12), orders)

    def test_invalid_inputs(self):
        code, _o, err = run_cli(["force-wave", "--slots", "48", "--poles", "8"])
        self.assertEqual(code, 2)
        self.assertIn("--speed-rpm", err)
        code, _o, err = run_cli(["force-wave", "--slots", "48", "--poles", "9", "--speed-rpm", "3000"])
        self.assertEqual(code, 2)
        code, _o, err = run_cli(["force-wave", "--slots", "48", "--poles", "8", "--speed-rpm", "3000", "--mode-freqs", "abc"])
        self.assertEqual(code, 2)
        self.assertIn("mode-freqs", err)


class TestTorqueRipple(unittest.TestCase):
    def test_basic_ripple_and_ideal_injection(self):
        d = run_json([
            "torque-ripple", "--slots", "12", "--poles", "10", "--speed-rpm", "3000",
            "--emf-harmonics", "5:2,7:1", "--rated-torque-nm", "20", "--cogging-torque-nm", "0.5",
        ])
        common_keys(self, d, "torque-ripple")
        self.assertIn("估算，不是有限元仿真", d["estimation_notice"])
        code, md_out, _err = run_cli([
            "torque-ripple", "--slots", "12", "--poles", "10", "--speed-rpm", "3000",
            "--emf-harmonics", "5:2,7:1", "--rated-torque-nm", "20", "--cogging-torque-nm", "0.5",
        ])
        self.assertEqual(code, 0)
        self.assertIn("估算，不是有限元仿真", md_out)
        b6 = [c for c in d["ripple_before"] if c["order_electrical"] == 6][0]
        self.assertAlmostEqual(b6["amplitude_pct_of_mean_torque"], 3.0, places=3)
        self.assertEqual(b6["order_mechanical"], 30)
        self.assertAlmostEqual(b6["frequency_hz"], 6 * 250.0, places=2)
        cog = d["cogging"]
        self.assertEqual(cog["lcm_q_2p"], 60)
        self.assertEqual(cog["periods_per_slot_pitch"], 5)
        self.assertAlmostEqual(cog["frequency_hz"], 60 * 3000 / 60.0, places=1)
        self.assertAlmostEqual(cog["amplitude_pct_of_rated_torque"], 0.5 * 0.5 / 20 * 100, places=3)
        theo = {t["emf_harmonic_order"]: t for t in d["theoretical_ripple_orders"]}
        self.assertEqual(theo[5]["torque_ripple_order_electrical"], 6)
        self.assertEqual(theo[7]["torque_ripple_order_electrical"], 6)
        self.assertEqual(theo[5]["torque_ripple_order_mechanical"], 30)
        ii = d["ideal_injection"]
        self.assertTrue(ii["available"])
        self.assertEqual(ii["target_order_electrical"], 6)
        self.assertAlmostEqual(ii["order5"]["amplitude_pct_of_I1"], 1.5, places=3)
        self.assertAlmostEqual(ii["order7"]["amplitude_pct_of_I1"], 1.5, places=3)
        self.assertAlmostEqual(abs(ii["order5"]["phase_deg"]), 180.0, places=1)
        self.assertAlmostEqual(abs(ii["order7"]["phase_deg"]), 180.0, places=1)
        self.assertLess(ii["residual_pct_after_ideal_injection"], 0.05)
        self.assertGreater(ii["suppression_pct"], 99.0)

    def test_injection_phase_matters(self):
        good = run_json([
            "torque-ripple", "--slots", "12", "--poles", "10", "--speed-rpm", "3000",
            "--emf-harmonics", "5:2,7:1", "--inject", "5:1.5:-180,7:1.5:-180",
        ])
        self.assertAlmostEqual(good["suppression"]["before_pct"], 3.0, places=3)
        self.assertLess(good["suppression"]["after_pct"], 0.05)
        self.assertGreater(good["suppression"]["suppression_pct"], 99.0)
        bad = run_json([
            "torque-ripple", "--slots", "12", "--poles", "10", "--speed-rpm", "3000",
            "--emf-harmonics", "5:2,7:1", "--inject", "5:1.5:0,7:1.5:0",
        ])
        self.assertLess(bad["suppression"]["suppression_pct"], 0.0)
        self.assertGreater(bad["suppression"]["after_pct"], bad["suppression"]["before_pct"])

    def test_no_harmonics_graceful(self):
        d = run_json(["torque-ripple", "--slots", "12", "--poles", "10"])
        self.assertEqual(d["ripple_before"], [])
        self.assertEqual(d["ripple_after"], [])
        self.assertFalse(d["ideal_injection"]["available"])
        self.assertEqual(d["cogging"]["lcm_q_2p"], 60)
        self.assertIsNone(d["cogging"]["frequency_hz"])
        self.assertTrue(any("未提供反电势谐波" in w for w in d["warnings"]))

    def test_invalid_harmonics(self):
        for spec in ("6:1", "1:1", "5", "abc:1", "5:-1"):
            code, _o, err = run_cli(["torque-ripple", "--slots", "12", "--poles", "10", "--emf-harmonics", spec])
            self.assertEqual(code, 2, f"spec={spec} 应返回退出码 2，stderr={err}")
        code, _o, err = run_cli(["torque-ripple", "--slots", "12", "--poles", "10", "--inject", "7:x"])
        self.assertEqual(code, 2)


class TestDriveMatching(unittest.TestCase):
    VEH = [
        "drive-matching", "--mass-kg", "1800", "--wheel-radius-m", "0.32", "--gear-ratio", "9.5",
        "--speed-kmh", "100", "--grade-pct", "5", "--cd-a", "0.65", "--accel-mps2", "1.0",
    ]

    def test_vehicle_operating_point_hand_calc(self):
        d = run_json(self.VEH)
        common_keys(self, d, "drive-matching")
        op = d["results"]["operating_point"]
        v = 100.0 / 3.6
        alpha = math.atan(0.05)
        f_roll = 1800 * 9.80665 * 0.012 * math.cos(alpha)
        f_grade = 1800 * 9.80665 * math.sin(alpha)
        f_aero = 0.5 * 1.225 * 0.65 * v * v
        f_acc = 1800 * 1.0
        f_tot = f_roll + f_grade + f_aero + f_acc
        n_m = v / (2 * math.pi * 0.32) * 9.5 * 60.0
        t_m = f_tot * 0.32 / (9.5 * 0.92)
        p_kw = f_tot * v / 0.92 / 1000.0
        self.assertAlmostEqual(op["rolling_resistance_n"], f_roll, places=2)
        self.assertAlmostEqual(op["grade_resistance_n"], f_grade, places=2)
        self.assertAlmostEqual(op["aero_drag_n"], f_aero, places=2)
        self.assertAlmostEqual(op["total_force_n"], f_tot, places=2)
        self.assertAlmostEqual(op["motor_speed_rpm"], n_m, places=2)
        self.assertAlmostEqual(op["motor_torque_nm"], t_m, places=2)
        self.assertAlmostEqual(op["motor_power_kw"], p_kw, places=2)

    def test_missing_cda_warning(self):
        args = [
            "drive-matching", "--mass-kg", "1800", "--wheel-radius-m", "0.32", "--gear-ratio", "9.5",
            "--speed-kmh", "100", "--grade-pct", "5",
        ]
        d = run_json(args)
        self.assertAlmostEqual(d["results"]["operating_point"]["aero_drag_n"], 0.0)
        self.assertTrue(any("--cd-a" in w for w in d["warnings"]))

    def test_risk_warnings(self):
        args = self.VEH + [
            "--motor-peak-torque-nm", "100", "--motor-continuous-torque-nm", "100",
            "--motor-max-speed-rpm", "7000", "--motor-peak-power-kw", "80",
        ]
        d = run_json(args)
        w = " ".join(d["warnings"])
        self.assertIn("超扭风险", w)
        self.assertIn("持续转矩不足", w)
        self.assertIn("超速风险", w)
        self.assertIn("功率不足风险", w)
        m = d["results"]["margins"]
        self.assertFalse(m["torque_vs_peak"]["ok"])
        self.assertFalse(m["speed_vs_max"]["ok"])

    def test_gear_ratio_matching_and_candidates(self):
        args = self.VEH + [
            "--motor-peak-torque-nm", "300", "--motor-max-speed-rpm", "14000",
            "--motor-peak-power-kw", "150", "--motor-base-speed-rpm", "4000",
            "--max-speed-kmh", "160", "--gear-candidates", "8,9.5,12,20",
        ]
        d = run_json(args)
        gm = d["results"]["gear_matching"]
        ri = gm["required_ratio_interval"]
        self.assertAlmostEqual(ri["i_min_from_peak_torque"], 3.7104, places=3)
        self.assertAlmostEqual(ri["i_max_from_max_speed_at_current_speed"], 16.8892, places=3)
        mc_ = gm["max_speed_check"]
        self.assertAlmostEqual(mc_["i_max_for_max_speed"], 10.5558, places=3)
        self.assertEqual(len(gm["candidates"]), 4)
        self.assertEqual([c["gear_ratio"] for c in gm["candidates"]], [8.0, 9.5, 12.0, 20.0])
        hw = {c["gear_ratio"]: c for c in gm["candidates"]}
        self.assertTrue(hw[9.5]["torque_ok"])
        self.assertTrue(hw[9.5]["speed_ok"])
        # 20 倍速比下超过 14000 rpm 最高转速
        self.assertFalse(hw[20.0]["speed_ok"])
        self.assertIn("field_weakening", d["results"]["margins"])
        self.assertTrue(d["results"]["margins"]["field_weakening"]["in_field_weakening"])

    def test_direct_mode_feasible_and_electrical(self):
        d = run_json([
            "drive-matching", "--speed-rpm", "3000", "--torque-nm", "100",
            "--poles", "8", "--flux-wb", "0.08", "--ld-h", "0.0003", "--lq-h", "0.0006",
            "--rs-ohm", "0.03", "--dc-bus-v", "400", "--current-limit-a", "250",
            "--motor-max-speed-rpm", "12000", "--motor-peak-torque-nm", "150",
        ])
        op = d["results"]["operating_point"]
        self.assertAlmostEqual(op["motor_power_kw"], 100 * 2 * math.pi * 3000 / 60 / 1000, places=3)
        ea = d["results"]["electrical_analysis"]
        self.assertAlmostEqual(ea["vmax_phase_peak_v"], 400 / math.sqrt(3), places=3)
        self.assertAlmostEqual(ea["characteristic_current_a"], 0.08 / 0.0003, places=3)
        mt = ea["mtpa_at_current_limit"]
        self.assertGreater(mt["beta_deg"], 0.0)
        self.assertLess(mt["id_a"], 0.0)
        self.assertAlmostEqual(mt["id_a"] ** 2 + mt["iq_a"] ** 2, 250.0 ** 2, places=1)
        self.assertGreater(mt["max_torque_nm"], 100.0)
        self.assertEqual(ea["region"], "恒转矩区（MTPA）")
        self.assertAlmostEqual(ea["base_speed"]["torque_nm"], mt["max_torque_nm"], places=3)
        so = ea["operating_point_solution"]
        self.assertTrue(so["feasible"])
        self.assertFalse(so["field_weakening"])
        self.assertLessEqual(so["voltage_phase_peak_v"], ea["vmax_phase_peak_v"] + 1e-6)
        self.assertLessEqual(so["current_amplitude_a"], 250.0 + 1e-6)

    def test_direct_mode_power_to_torque(self):
        d = run_json(["drive-matching", "--speed-rpm", "3000", "--power-kw", "30"])
        op = d["results"]["operating_point"]
        expected = 30 * 1000 / (2 * math.pi * 3000 / 60)
        self.assertAlmostEqual(op["motor_torque_nm"], expected, places=2)
        self.assertAlmostEqual(op["motor_power_kw"], 30.0, places=3)
        self.assertTrue(any("未提供 --motor-peak-torque-nm" in w for w in d["warnings"]) or d["not_evaluated"])

    def test_direct_mode_overspeed_and_infeasible(self):
        d = run_json([
            "drive-matching", "--speed-rpm", "13000", "--torque-nm", "100",
            "--poles", "8", "--flux-wb", "0.08", "--ld-h", "0.0003", "--lq-h", "0.0006",
            "--dc-bus-v", "300", "--current-limit-a", "250", "--motor-max-speed-rpm", "12000",
        ])
        self.assertTrue(any("超速风险" in w for w in d["warnings"]))
        ea = d["results"]["electrical_analysis"]
        self.assertFalse(ea["operating_point_solution"]["feasible"])
        self.assertTrue(any("不可达" in w for w in d["warnings"]))

    def test_invalid_inputs(self):
        code, _o, err = run_cli(["drive-matching"])
        self.assertEqual(code, 2)
        self.assertIn("缺少工况输入", err)
        code, _o, err = run_cli(["drive-matching", "--speed-rpm", "0", "--power-kw", "10"])
        self.assertEqual(code, 2)
        self.assertIn("转速为 0", err)
        code, _o, err = run_cli(["drive-matching", "--mass-kg", "1800", "--wheel-radius-m", "0.32", "--speed-kmh", "100"])
        self.assertEqual(code, 2)
        self.assertIn("gear-ratio", err)
        code, _o, err = run_cli(self.VEH + ["--grade-deg", "20"])
        self.assertEqual(code, 2)
        self.assertIn("不一致", err)
        code, _o, err = run_cli(["drive-matching", "--speed-rpm", "3000", "--torque-nm", "100", "--mode", "bogus"])
        self.assertEqual(code, 2)
        self.assertIn("参数错误", err)


class TestControlInit(unittest.TestCase):
    BASE = [
        "control-init", "--pole-pairs", "4", "--rs-ohm", "0.1", "--ld-h", "0.0005", "--lq-h", "0.0008",
        "--flux-wb", "0.05", "--dc-bus-v", "300", "--switching-freq-hz", "10000",
    ]

    def test_current_loop_pi_hand_calc(self):
        d = run_json(self.BASE + ["--current-bw-hz", "500"])
        common_keys(self, d, "control-init")
        cl = d["current_loop"]
        wc = 2 * math.pi * 500
        self.assertAlmostEqual(cl["d_axis"]["Kp_v_per_a"], wc * 0.0005, places=5)
        self.assertAlmostEqual(cl["d_axis"]["Ki_v_per_a_s"], wc * 0.1, places=4)
        self.assertAlmostEqual(cl["q_axis"]["Kp_v_per_a"], wc * 0.0008, places=5)
        self.assertAlmostEqual(cl["q_axis"]["Ki_v_per_a_s"], wc * 0.1, places=4)
        self.assertAlmostEqual(cl["d_axis"]["Ki_discrete_per_sample"], wc * 0.1 / 10000, places=7)
        self.assertAlmostEqual(cl["d_axis"]["voltage_limit_v"], 300 / math.sqrt(3), places=3)
        self.assertAlmostEqual(d["electrical_time_constants_s"]["Td_ld_over_r"], 0.005, places=8)
        self.assertAlmostEqual(d["electrical_time_constants_s"]["Tq_lq_over_r"], 0.008, places=8)
        self.assertTrue(any("--current-bw-hz" in w for w in run_json(self.BASE)["warnings"]))

    def test_speed_loop_and_mtpa_ipm(self):
        d = run_json(self.BASE + [
            "--rated-current-a", "80", "--inertia-kgm2", "0.01", "--speed-rpm", "3000",
        ])
        sl = d["speed_loop"]
        self.assertTrue(sl["available"])
        self.assertAlmostEqual(sl["bandwidth_hz"], 50.0, places=3)
        mt = d["mtpa"]
        pt = mt["point"]
        self.assertIn("内置式", mt["motor_type"])
        self.assertGreater(pt["beta_deg"], 0.0)
        self.assertLess(pt["id_a"], 0.0)
        self.assertAlmostEqual(pt["id_a"] ** 2 + pt["iq_a"] ** 2, 80.0 ** 2, places=1)
        # 转矩公式独立复算
        t_calc = 1.5 * 4 * (0.05 * pt["iq_a"] + (0.0005 - 0.0008) * pt["id_a"] * pt["iq_a"])
        self.assertAlmostEqual(pt["torque_nm"], t_calc, places=2)
        self.assertAlmostEqual(mt["Kt_nominal_nm_per_a_peak"], 1.5 * 4 * 0.05, places=6)
        kt = sl["Kt_used_nm_per_a_peak"]
        ws = 2 * math.pi * 50.0
        self.assertAlmostEqual(sl["Kp_nm_per_rad_per_s"], 2 * 1.0 * 0.01 * ws / kt, places=3)
        self.assertAlmostEqual(sl["Ki_nm_per_rad"], 0.01 * ws * ws / kt, places=2)
        # 电压椭圆与基速
        vl = d["voltage_limit"]
        vmax = 300 / math.sqrt(3)
        self.assertAlmostEqual(vl["vmax_phase_peak_v"], vmax, places=3)
        fw = vl["field_weakening"]
        self.assertAlmostEqual(fw["characteristic_current_a"], 0.05 / 0.0005, places=3)
        self.assertAlmostEqual(fw["no_load_base_speed_rpm"], vmax / 0.05 / 4 * 60 / (2 * math.pi), places=1)
        self.assertGreater(fw["base_speed_rpm"], 0.0)
        ell = vl["ellipse_at_speed"]
        omega_e = 2 * math.pi * 3000 / 60 * 4
        self.assertAlmostEqual(ell["center_id_a"], -100.0, places=2)
        self.assertAlmostEqual(ell["semi_axis_id_a"], vmax / (omega_e * 0.0005), places=2)
        self.assertAlmostEqual(ell["semi_axis_iq_a"], vmax / (omega_e * 0.0008), places=2)
        self.assertTrue(ell["mtpa_point_inside_voltage_ellipse"])
        self.assertTrue(ell["feasible_operating_point"]["feasible"])

    def test_spm_zero_beta(self):
        d = run_json([
            "control-init", "--poles", "8", "--rs-ohm", "0.1", "--ld-h", "0.0005", "--lq-h", "0.0005",
            "--flux-wb", "0.05", "--dc-bus-v", "300", "--switching-freq-hz", "10000", "--rated-current-a", "50",
        ])
        self.assertIn("表贴式", d["motor_type"])
        pt = d["mtpa"]["point"]
        self.assertAlmostEqual(pt["beta_deg"], 0.0, places=6)
        self.assertAlmostEqual(pt["id_a"], 0.0, places=6)
        self.assertAlmostEqual(pt["iq_a"], 50.0, places=4)
        self.assertAlmostEqual(pt["torque_nm"], 1.5 * 4 * 0.05 * 50.0, places=4)
        self.assertFalse(d["speed_loop"]["available"])
        self.assertTrue(any("--inertia-kgm2" in t for t in d["not_evaluated"]))

    def test_bandwidth_warning(self):
        d = run_json(self.BASE + ["--current-bw-hz", "3000"])
        self.assertTrue(any("1/4" in w for w in d["warnings"]))
        d2 = run_json(self.BASE + ["--current-bw-hz", "1500"])
        self.assertTrue(any("f_sw/10" in w for w in d2["warnings"]))

    def test_invalid_inputs(self):
        code, _o, err = run_cli(["control-init", "--poles", "8"])
        self.assertEqual(code, 2)
        self.assertIn("缺少必填参数", err)
        code, _o, err = run_cli(self.BASE + ["--poles", "10"])
        self.assertEqual(code, 2)
        self.assertIn("不一致", err)
        code, _o, err = run_cli(self.BASE + ["--current-bw-hz", "0"])
        self.assertEqual(code, 2)


class TestLossEfficiency(unittest.TestCase):
    BASE = [
        "loss-efficiency", "--pole-pairs", "4", "--rs-ohm", "0.03", "--ld-h", "0.0003", "--lq-h", "0.0006",
        "--flux-wb", "0.08", "--speeds", "1000,3000,6000", "--torques", "0,25,50,75",
        "--dc-bus-v", "400", "--current-limit-a", "250", "--iron-loss-w", "300", "--iron-loss-ref-rpm", "3000",
        "--friction-torque-nm", "1", "--stray-loss-pct", "0.5",
    ]

    def test_contract_and_grid(self):
        d = run_json(self.BASE)
        self.assertEqual(d["schema"], "motor-design-calc/efficiency-map/v1")
        self.assertEqual(d["command"], "loss-efficiency")
        self.assertEqual(d["model"], "simplified-analytical-loss-model")
        self.assertIn("简化解析模型估算", d["disclaimer"])
        for key in (
            "metadata", "inputs", "units", "speed_rpm", "torque_nm", "efficiency_pct", "feasible",
            "phase_current_a", "current_angle_deg", "losses", "limits", "assumptions", "warnings", "not_evaluated",
        ):
            self.assertIn(key, d)
        self.assertEqual(d["metadata"]["grid_shape"], {"speed_points": 3, "torque_points": 4})
        self.assertEqual(d["speed_rpm"], [1000, 3000, 6000])
        self.assertEqual(d["torque_nm"], [0, 25, 50, 75])
        self.assertEqual(d["units"]["current"], "A_peak")
        self.assertEqual(d["units"]["efficiency"], "%")
        for grid_name in ("efficiency_pct", "feasible", "phase_current_a", "current_angle_deg"):
            grid = d[grid_name]
            self.assertEqual(len(grid), 3)
            self.assertTrue(all(len(row) == 4 for row in grid))
        for lname in ("copper_w", "iron_w", "mechanical_w", "stray_w", "input_w", "output_w"):
            grid = d["losses"][lname]
            self.assertEqual(len(grid), 3)
            self.assertTrue(all(len(row) == 4 for row in grid))
        # 零转矩点效率为 null，feasible 为 true
        for i in range(3):
            self.assertIsNone(d["efficiency_pct"][i][0])
            self.assertTrue(d["feasible"][i][0])
            self.assertEqual(d["losses"]["output_w"][i][0], 0.0)
            self.assertEqual(d["losses"]["copper_w"][i][0], 0.0)
        # 非零转矩点有合理效率
        for i in range(3):
            for j in (1, 2, 3):
                eff = d["efficiency_pct"][i][j]
                self.assertIsNotNone(eff)
                self.assertGreater(eff, 70.0)
                self.assertLess(eff, 99.0)
        self.assertTrue(all(flag for row in d["feasible"] for flag in row))
        self.assertTrue(d["limits"]["voltage_constrained"])
        self.assertTrue(d["limits"]["current_constrained"])
        self.assertEqual(d["limits"]["infeasible_points"], 0)
        self.assertAlmostEqual(d["limits"]["vmax_phase_peak_v"], 400 / math.sqrt(3), places=2)

    def test_point_hand_calc(self):
        d = run_json(self.BASE)
        i, j = 1, 1  # 3000 rpm, 25 N·m
        omega = 2 * math.pi * 3000 / 60
        cur = d["phase_current_a"][i][j]
        # 铜损 = 1.5 * R * I_peak^2
        self.assertAlmostEqual(d["losses"]["copper_w"][i][j], 1.5 * 0.03 * cur * cur, places=1)
        out_w = 25.0 * omega
        self.assertAlmostEqual(d["losses"]["output_w"][i][j], out_w, places=1)
        self.assertAlmostEqual(d["losses"]["mechanical_w"][i][j], 1.0 * omega, places=1)
        self.assertAlmostEqual(d["losses"]["stray_w"][i][j], 0.005 * out_w, places=1)
        # 3000 rpm、零转矩为空载 λ=ψf，铁损正好等于基准 300 W
        self.assertAlmostEqual(d["losses"]["iron_w"][i][0], 300.0, places=3)
        # 效率一致性
        eff = d["losses"]["output_w"][i][j] / d["losses"]["input_w"][i][j] * 100
        self.assertAlmostEqual(d["efficiency_pct"][i][j], eff, places=2)
        # 输入 = 输出 + 各项损耗
        total = (
            d["losses"]["output_w"][i][j]
            + d["losses"]["copper_w"][i][j]
            + d["losses"]["iron_w"][i][j]
            + d["losses"]["mechanical_w"][i][j]
            + d["losses"]["stray_w"][i][j]
        )
        self.assertAlmostEqual(d["losses"]["input_w"][i][j], total, places=1)

    def test_temperature_correction(self):
        d = run_json(self.BASE + ["--temp-c", "100"])
        expected_r = 0.03 * (1 + 0.00393 * 80)
        self.assertAlmostEqual(d["inputs"]["rs_ohm_at_temp_c"], expected_r, places=6)
        self.assertTrue(any("温度" in w for w in d["warnings"]))
        d_ref = run_json(self.BASE)
        self.assertGreater(d["losses"]["copper_w"][1][2], d_ref["losses"]["copper_w"][1][2])

    def test_infeasible_points_and_zero_torque_grid(self):
        d = run_json([
            "loss-efficiency", "--pole-pairs", "4", "--rs-ohm", "0.03", "--ld-h", "0.0003",
            "--lq-h", "0.0006", "--flux-wb", "0.08", "--speeds", "3000", "--torques", "0,100",
            "--current-limit-a", "100",
        ])
        self.assertEqual(d["efficiency_pct"], [[None, None]])
        self.assertEqual(d["feasible"], [[True, False]])
        self.assertEqual(d["limits"]["infeasible_points"], 1)
        self.assertIsNone(d["limits"]["vmax_phase_peak_v"])
        self.assertFalse(d["limits"]["voltage_constrained"])
        self.assertTrue(any("不可达" in w for w in d["warnings"]))
        self.assertTrue(any("--dc-bus-v" in w for w in d["warnings"]))
        self.assertTrue(any("--iron-loss-w" in w for w in d["warnings"]))

    def test_files_and_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            out_json = tmp_path / "map.json"
            out_md = tmp_path / "map.md"
            out_csv = tmp_path / "map.csv"
            code, out, err = run_cli(self.BASE + [
                "--out-json", str(out_json), "--out-md", str(out_md), "--out-csv", str(out_csv), "--quiet",
            ])
            self.assertEqual(code, 0, err)
            self.assertEqual(out.strip(), "")
            self.assertTrue(out_json.is_file() and out_md.is_file() and out_csv.is_file())
            data = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(data["schema"], "motor-design-calc/efficiency-map/v1")
            md = out_md.read_text(encoding="utf-8")
            self.assertIn("简化解析模型估算，不能替代实测效率 map 或有限元仿真", md)
            with out_csv.open("r", encoding="utf-8", newline="") as f:
                rows = list(csv.reader(f))
            self.assertEqual(
                rows[0],
                [
                    "speed_rpm", "torque_nm", "feasible", "efficiency_pct", "phase_current_a", "current_angle_deg",
                    "copper_loss_w", "iron_loss_w", "mechanical_loss_w", "stray_loss_w", "input_power_w", "output_power_w",
                ],
            )
            self.assertEqual(len(rows), 1 + 3 * 4)
            self.assertEqual(rows[1][0], "1000")
            self.assertEqual(rows[1][1], "0")
            self.assertEqual(rows[1][3], "")  # 零转矩点效率留空

    def test_grid_range_syntax(self):
        d = run_json([
            "loss-efficiency", "--pole-pairs", "4", "--rs-ohm", "0.03", "--ld-h", "0.0003",
            "--lq-h", "0.0006", "--flux-wb", "0.08", "--speeds", "0:3000:1500", "--torques", "0:50:25",
        ])
        self.assertEqual(d["speed_rpm"], [0, 1500, 3000])
        self.assertEqual(d["torque_nm"], [0, 25, 50])

    def test_invalid_inputs(self):
        code, _o, err = run_cli(self.BASE + ["--iron-loss-ref-rpm", ""])
        self.assertEqual(code, 2)
        code, _o, err = run_cli([
            "loss-efficiency", "--pole-pairs", "4", "--rs-ohm", "0.03", "--ld-h", "0.0003",
            "--lq-h", "0.0006", "--flux-wb", "0.08", "--speeds", "1000", "--torques", "10", "--iron-loss-w", "300",
        ])
        self.assertEqual(code, 2)
        self.assertIn("--iron-loss-ref-rpm", err)
        code, _o, err = run_cli([
            "loss-efficiency", "--pole-pairs", "4", "--rs-ohm", "0.03", "--ld-h", "0.0003",
            "--lq-h", "0.0006", "--flux-wb", "0.08", "--speeds", "3000:1000:500", "--torques", "10",
        ])
        self.assertEqual(code, 2)
        self.assertIn("终点", err)
        code, _o, err = run_cli([
            "loss-efficiency", "--pole-pairs", "4", "--rs-ohm", "0.03", "--ld-h", "0.0003",
            "--lq-h", "0.0006", "--flux-wb", "0.08", "--speeds", "1000", "--torques", "-10",
        ])
        self.assertEqual(code, 2)
        self.assertIn("必须 ≥ 0", err)
        code, _o, err = run_cli(["loss-efficiency", "--speeds", "1000", "--torques", "10"])
        self.assertEqual(code, 2)
        self.assertIn("缺少必填参数", err)


class TestEntryPoint(unittest.TestCase):
    def test_no_args_shows_help(self):
        code, out, _err = run_cli([])
        self.assertEqual(code, 0)
        self.assertIn("motor-design-calc", out)
        for name in ("slot-pole-winding", "force-wave", "torque-ripple", "drive-matching", "control-init", "loss-efficiency"):
            self.assertIn(name, out)

    def test_version(self):
        code, out, _err = run_cli(["--version"])
        self.assertEqual(code, 0)
        self.assertIn(mc.TOOL_VERSION, out)

    def test_references_exist(self):
        for rel in (
            "SKILL.md", "scripts/motor_calc.py", "references/formulas.md",
            "references/efficiency_map_json_contract.md", "tests/test_motor_calc.py",
        ):
            self.assertTrue((SKILL_DIR / rel).is_file(), f"缺少 {rel}")


if __name__ == "__main__":
    unittest.main()
