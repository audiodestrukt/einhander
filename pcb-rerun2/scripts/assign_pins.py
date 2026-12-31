#!/usr/bin/env python3
"""Choose which chip pin carries each freely assignable signal, so the signals leave the chip in the order their
destinations sit in. Do this BEFORE placement tuning or routing: it removes crossings no router can.

  python3 assign_pins.py spec.json [-o assignment.json]

Many chips let plain GPIO, I2C, PWM, UART and similar functions go to any of a pool of pins (Rockchip "matrix IO",
RP2040, ESP32, STM32 remap, any FPGA). spec.json:
  {"signals": {"SCL": [x, y], ...},          where each signal has to go on the board (connector pad, part pin), mm
   "pins":    {"GPIO0_A1": [x, y], ...},     where each candidate pin is, same frame
   "forbid":  [["LCD_BL", "GPIO0_A2"], ...],     pairs that must not happen (a pin pulled up at reset for a signal
                                                 that must start low, a pin without the needed function)
   "only":    {"SCL": ["GPIO0_A0", "GPIO0_A1"]}, optional: restrict a signal to these pins
   "weights": [1.0, 0.5]}                    optional: cost = wx*dx^2 + wy*|dy| (default 1, 0.5)
The cost is an exact assignment (Hungarian method) on distance, with the axis ALONG the chip edge squared so that
order is kept and the axis away from the chip counted lightly. Swap x and y in the spec, or set weights, for
signals leaving a vertical edge. Fixed-function pins (clocks, USB, storage) do not belong in the spec.
Prints the assignment and writes it as JSON; apply it in the design's pin map, then check with
placement_score.py (ratsnest crossings) before and after.
"""
import json, sys, argparse
import numpy as np
from scipy.optimize import linear_sum_assignment
ap = argparse.ArgumentParser(); ap.add_argument("spec"); ap.add_argument("-o", "--output")
A = ap.parse_args(); sp = json.load(open(A.spec))
sig, pin = list(sp["signals"]), list(sp["pins"])
if len(sig) > len(pin): sys.exit(f"assign_pins: {len(sig)} signals but only {len(pin)} pins")
wx, wy = sp.get("weights", [1.0, 0.5]); forbid = {tuple(f) for f in sp.get("forbid", [])}; only = sp.get("only", {})
BIG = 1e9
cost = np.zeros((len(sig), len(pin)))
for i, s in enumerate(sig):
    for j, p in enumerate(pin):
        (x, y), (a, b) = sp["signals"][s], sp["pins"][p]
        cost[i, j] = BIG if (s, p) in forbid or (s in only and p not in only[s]) else wx * (a - x) ** 2 + wy * abs(b - y)
r, c = linear_sum_assignment(cost)
if cost[r, c].max() >= BIG: sys.exit("assign_pins: no assignment satisfies forbid/only: " + ", ".join(sig[i] for i, j in zip(r, c) if cost[i, j] >= BIG))
out = {sig[i]: pin[j] for i, j in zip(r, c)}
for s in sig: print(f"{s:14s} -> {out[s]}")
print(f"assign_pins: {len(sig)} signals, total cost {cost[r, c].sum():.1f}")
if A.output: json.dump(out, open(A.output, "w"), indent=1)
