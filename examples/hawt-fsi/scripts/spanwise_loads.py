"""Spanwise load distributions from Fluent blade-wall CSV exports (map_loads.py format).

usage: python spanwise_loads.py out.png label1=file1.csv label2=file2.csv ...
Plots, per metre of span, the out-of-plane load (thrust, -Fz) and the in-plane driving load
(tangential force in the direction of rotation, i.e. -F_theta for Omega < 0), plus their
cumulative root bending moments. Blade 1 lies along -x, so r = |x| and the direction of
rotation at blade 1 is +y.
"""
import sys
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
sys.path.insert(0, __file__.rsplit("\\", 1)[0])
from map_loads import read_fluent_csv, forces

NB = 40
out = sys.argv[1]
fig, ax = plt.subplots(1, 3, figsize=(15, 4.6))
rows = []
for arg in sys.argv[2:]:
    lab, path = arg.split("=", 1)
    X, A, F = forces(read_fluent_csv(path))
    r = np.hypot(X[:, 0], X[:, 1])
    th = np.arctan2(X[:, 1], X[:, 0])
    ft = -np.sin(th) * F[:, 0] + np.cos(th) * F[:, 1]          # tangential (+theta) force
    fdrive = -ft                                                  # rotation is -theta (Omega < 0)
    thrust = -F[:, 2]
    rb = np.linspace(1.45, 30.55, NB + 1)
    rc = 0.5 * (rb[1:] + rb[:-1])
    dr = np.diff(rb)
    T = np.array([thrust[(r >= a) & (r < b)].sum() for a, b in zip(rb[:-1], rb[1:])]) / dr
    D = np.array([fdrive[(r >= a) & (r < b)].sum() for a, b in zip(rb[:-1], rb[1:])]) / dr
    Mflap = np.array([((rc - 1.45) * T * dr)[rc > x].sum() for x in rb[:-1]])
    ax[0].plot(rc, T / 1e3, label=lab)
    ax[1].plot(rc, D / 1e3, label=lab)
    ax[2].plot(rb[:-1], Mflap / 1e3, label=lab)
    rows.append((lab, thrust.sum() / 1e3, (r * fdrive).sum() / 1e3, Mflap[0] / 1e3))
ax[0].set(xlabel="r [m]", ylabel="thrust per span [kN/m]", title="Out-of-plane (flapwise) load")
ax[1].set(xlabel="r [m]", ylabel="driving force per span [kN/m]", title="In-plane (torque) load")
ax[2].set(xlabel="r [m]", ylabel="flapwise moment [kNm]", title="Flapwise bending moment about the root")
for a in ax:
    a.grid(alpha=0.3)
    a.legend(fontsize=8)
fig.tight_layout()
fig.savefig(out, dpi=150)
for lab, T, Q, M in rows:
    print("%-28s thrust %7.2f kN  torque %8.1f kNm  root flap moment %8.1f kNm" % (lab, T, Q, M))
