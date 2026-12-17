"""Mean/min/max of the last N iterations of Fluent report files.
usage: python case_stats.py <torque.out> <thrust.out> [N=150] [scale_torque=1]"""
import sys
import numpy as np


def last(path, n):
    rows = [l.split() for l in open(path) if l[:1].isdigit()]
    return np.array([float(r[1]) for r in rows])[-n:]


tq, th = sys.argv[1], sys.argv[2]
n = int(sys.argv[3]) if len(sys.argv) > 3 else 150
s = float(sys.argv[4]) if len(sys.argv) > 4 else 1.0
t = last(tq, n) * s
h = last(th, n)
print("torque/blade mean %.1f kNm (min %.1f max %.1f, std %.1f)  thrust/blade %.2f kN  rotor P %.1f kW"
      % (t.mean() / 1e3, t.min() / 1e3, t.max() / 1e3, t.std() / 1e3, h.mean() / 1e3, -3 * t.mean() * 1.338 / 1e3))
