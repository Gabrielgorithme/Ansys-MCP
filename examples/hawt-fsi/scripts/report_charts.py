"""Summary charts for the report: power vs yaw, normalised power vs yaw, tip deflection vs yaw.
Colour = blade (blue unswept, orange swept), line style = source (solid CFD/FSI, dashed article)."""
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

OUT = r"C:\path\to\hawt-fsi\figures"
BLUE, ORANGE, INK, INK2 = "#257de0", "#f47230", "#191919", "#666666"
yaw = np.array([0, 10, 30, 60])
P = {"unswept": [600, 578, 458, 131], "swept": [573, 553, 444, 126]}
P_art = {"unswept": [283.6, 277.9, 251.1, 90.7], "swept": [303.9, 293.8, 270.7, 106.3]}
D = {"unswept": [0.5254, 0.5241, 0.4927, 0.3174], "swept": [0.5920, 0.6027, 0.5920, 0.4102]}
D_art = {"unswept": [0.5258, 0.53605, 0.58075, 0.46966], "swept": [0.49478, 0.53119, 0.57892, 0.43466]}
COL = {"unswept": BLUE, "swept": ORANGE}

plt.rcParams.update({"font.family": "Arial", "font.size": 10, "axes.edgecolor": INK2, "axes.labelcolor": INK,
                     "xtick.color": INK2, "ytick.color": INK2, "axes.spines.top": False,
                     "axes.spines.right": False, "lines.linewidth": 2})


def style(ax, ylabel):
    ax.set_xlabel("Yaw angle [deg]")
    ax.set_ylabel(ylabel)
    ax.set_xticks(yaw)
    ax.grid(axis="y", color="#e5e5e5", linewidth=0.8)
    ax.set_axisbelow(True)


def two_source(ax, ours, art, ours_lbl, art_lbl, fmt):
    for b in ["unswept", "swept"]:
        ax.plot(yaw, ours[b], "-o", color=COL[b], markersize=7, markeredgecolor="white", markeredgewidth=1.5,
                label="%s, %s" % (b.capitalize(), ours_lbl))
        ax.plot(yaw, art[b], "--s", color=COL[b], markersize=6, markeredgecolor="white", markeredgewidth=1.5,
                label="%s, %s" % (b.capitalize(), art_lbl))
    ax.legend(frameon=False, fontsize=9, handlelength=4)


fig, ax = plt.subplots(figsize=(6.2, 3.8), dpi=200)
two_source(ax, P, P_art, "this work (CFD)", "article", "%.0f kW")
style(ax, "Rotor power [kW]")
ax.set_ylim(0, 680)
fig.tight_layout()
fig.savefig(OUT + r"\summary_power_vs_yaw.png")

fig, ax = plt.subplots(figsize=(6.2, 3.8), dpi=200)
g = np.linspace(0, 60, 61)
ax.plot(g, np.cos(np.radians(g)), ":", color=INK2, linewidth=1.5)
ax.plot(g, np.cos(np.radians(g)) ** 2, "-.", color=INK2, linewidth=1.5)
ax.text(61, np.cos(np.radians(60)), "cos \u03b3", color=INK2, fontsize=9, va="center")
ax.text(61, np.cos(np.radians(60)) ** 2, "cos\u00b2 \u03b3", color=INK2, fontsize=9, va="center")
Pn = {b: np.array(P[b]) / P[b][0] for b in P}
Pan = {b: np.array(P_art[b]) / P_art[b][0] for b in P}
two_source(ax, Pn, Pan, "this work (CFD)", "article", "")
style(ax, "P(\u03b3) / P(0\u00b0)")
ax.set_xlim(-2, 68)
ax.set_ylim(0, 1.08)
fig.tight_layout()
fig.savefig(OUT + r"\summary_power_ratio_vs_yaw.png")

fig, ax = plt.subplots(figsize=(6.2, 3.8), dpi=200)
two_source(ax, D, D_art, "this work (one-way FSI)", "article", "%.3f m")
style(ax, "Max. total deformation [m]")
ax.set_ylim(0, 0.7)
fig.tight_layout()
fig.savefig(OUT + r"\summary_deflection_vs_yaw.png")
print("ok")

