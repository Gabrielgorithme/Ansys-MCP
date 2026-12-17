"""
Parametric HAWT blade (Thangavelu et al. 2021 / Dai et al. 2017) -> STEP files.

Frame (same as article Fig. 3): rotor axis = z, wind travels toward -z (inlet at +z),
rotor turns clockwise seen from upwind (Omega = -1.338 rad/s about +z).
Blade 1 points along -x (azimuth 180 deg), blades 2/3 at 60 / 300 deg.
Units in the STEP files: millimetres.

Article data (Table 1-2):
  blade length L = 29.1 m, root flange at r = 1.45 m  -> R = 30.55 m
  max chord 3.3 m, tip chord 0.9 m, linear taper 0.1 m/m  -> max chord 24 m from tip
  twist 0.333 deg/m linear, NACA 4443 (max chord) -> NACA 4412 (tip)
  sweep (STAR): y = d_tip*((x-x_start)/(L-x_start))**g, x_start=14.55, g=2, d_tip=2.8 m
Assumptions (not given in the article, stated in the report):
  root cylinder dia 1.8 m from x=0 to 1.0 m, smooth blend to max-chord airfoil at x=5.1 m
  pitch axis at 30 % chord (NACA 4-digit max thickness location)
  twist 0 at tip, blade pitch 0; constant twist (8.0 deg) inboard of max chord
  sweep in the rotor plane, aft (toward the trailing edge)
  closed (sharp) trailing edge
"""
import json
import sys
from pathlib import Path

import numpy as np

L = 29.1
R_ROOT = 1.45
C_MAX, C_TIP = 3.3, 0.9
TAPER = 0.1
X_MAXC = L - (C_MAX - C_TIP) / TAPER          # 5.1 m
TWIST_RATE = 0.333                             # deg/m
TC_MAXC, TC_TIP = 0.43, 0.12
D_ROOT = 1.8
X_CYL = 1.0
PITCH_AX = 0.30
X_START, GAMMA, D_TIP = 14.55, 2.0, 2.8
N_SIDE = 35                                    # points per airfoil side (70 made Fluent CAD faceting crawl)
TE_THICK = 0.006                               # blunt TE, fraction of chord (sharp TE -> collapsed prisms, divergence)


def chord(x):
    return np.where(x >= X_MAXC, C_MAX - TAPER * (x - X_MAXC), C_MAX)


def twist(x):
    return np.where(x >= X_MAXC, TWIST_RATE * (L - x), TWIST_RATE * (L - X_MAXC))


def tc(x):
    return np.where(x >= X_MAXC, TC_MAXC + (TC_TIP - TC_MAXC) * (x - X_MAXC) / (L - X_MAXC), TC_MAXC)


def sweep(x, swept):
    if not swept:
        return np.zeros_like(np.asarray(x, float))
    s = np.clip((np.asarray(x, float) - X_START) / (L - X_START), 0, None)
    return D_TIP * s ** GAMMA


def naca4(t, m=0.04, p=0.4, n=N_SIDE):
    """NACA 4-digit with a blunt TE of TE_THICK*c (thickness added linearly from the LE).
    Returns (X, Y) unit chord, ordered TE(upper)->upper->LE->lower->TE(lower)."""
    beta = np.linspace(0, np.pi, n)
    xc = 0.5 * (1 - np.cos(beta))
    yt = 5 * t * (0.2969 * np.sqrt(xc) - 0.1260 * xc - 0.3516 * xc**2 + 0.2843 * xc**3 - 0.1036 * xc**4)
    yt = yt + 0.5 * TE_THICK * xc
    yc = np.where(xc < p, m / p**2 * (2 * p * xc - xc**2), m / (1 - p) ** 2 * ((1 - 2 * p) + 2 * p * xc - xc**2))
    dy = np.where(xc < p, 2 * m / p**2 * (p - xc), 2 * m / (1 - p) ** 2 * (p - xc))
    th = np.arctan(dy)
    xu, yu = xc - yt * np.sin(th), yc + yt * np.cos(th)
    xl, yl = xc + yt * np.sin(th), yc - yt * np.cos(th)
    X = np.concatenate([xu[::-1], xl[1:]])
    Y = np.concatenate([yu[::-1], yl[1:]])
    return X, Y


def circle_like(n=N_SIDE):
    """Circle (unit dia, centred at origin) with the same point count/ordering as naca4."""
    beta = np.linspace(0, np.pi, n)
    xc = 0.5 * (1 - np.cos(beta))            # 0..1, same spacing as naca4
    # open by the blunt-TE gap of the max-chord section, so every section has a TE segment
    eps = np.arcsin(TE_THICK * C_MAX / D_ROOT)
    psi = np.concatenate([eps + (np.pi - eps) * xc, np.pi + (np.pi - eps) * xc[1:]])  # TE(+X) -> LE(-X) -> TE
    return 0.5 * np.cos(psi), 0.5 * np.sin(psi)


def section_2d(x):
    """Section in airfoil frame (X' chordwise from pitch axis, + toward TE; Y' toward suction side), metres."""
    c, t, th = float(chord(x)), float(tc(x)), float(twist(x))
    Xa, Ya = naca4(t)
    Xa = (Xa - PITCH_AX) * c
    Ya = Ya * c
    if x < X_MAXC:   # root blend: circle -> max-chord airfoil
        Xc, Yc = circle_like()
        Xc, Yc = Xc * D_ROOT, Yc * D_ROOT
        w = 0.0 if x <= X_CYL else (x - X_CYL) / (X_MAXC - X_CYL)
        w = w * w * (3 - 2 * w)  # smoothstep
        Xa, Ya = (1 - w) * Xc + w * Xa, (1 - w) * Yc + w * Ya
    # twist: TE rotates toward the suction side (+Y') by th -> AoA = phi - th
    a = np.radians(th)
    Xr = Xa * np.cos(a) - Ya * np.sin(a)
    Yr = Xa * np.sin(a) + Ya * np.cos(a)
    return Xr, Yr


def section_3d(x, swept):
    """Blade along +x (radial), moving toward -y, wind toward -z.
    chord +X' -> +y (TE aft), suction side +Y' -> -z (downwind)."""
    Xr, Yr = section_2d(x)
    r = R_ROOT + x
    return np.column_stack([np.full_like(Xr, r), Xr + sweep(x, swept), -Yr])


def stations():
    xs = [0.0, 0.5, X_CYL, 2.0, 3.0, 4.0, X_MAXC]
    xs += list(np.linspace(X_MAXC, L, 21)[1:])
    return np.array(sorted(set(np.round(xs, 6))))


def build(swept, outdir):
    import cadquery as cq

    # One shared parameter vector for every section (chord-length of a reference NACA 4420):
    # identical knot vectors -> the loft needs no knot merging (otherwise ~27x69 knots, 5+ MB
    # per blade and Fluent's CAD faceting takes forever).
    # Each section = 2 splines (upper TE->LE, lower LE->TE) meeting at the LE with a shared
    # tangent: the loft gives 2 open faces (suction/pressure) and no closed seam at the sharp TE
    # (a single closed spline made Fluent's tessellation fail on the skin).
    n = N_SIDE
    Xr, Yr = naca4(0.20)

    def _par(X, Y):
        s = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(X), np.diff(Y)))])
        return list(s / s[-1])

    par_u, par_l = _par(Xr[:n], Yr[:n]), _par(Xr[n - 1:], Yr[n - 1:])
    unit = lambda v: cq.Vector(*(v / np.linalg.norm(v)))
    wires = []
    for x in stations():
        P = section_3d(x, swept) * 1000.0          # mm, TE -> upper -> LE -> lower -> TE
        a = np.radians(float(twist(x)))
        t_le = unit(np.array([0.0, np.sin(a), np.cos(a)]))   # (0,-1) in airfoil frame, twisted, mapped to 3D
        up = [cq.Vector(*p) for p in P[:n]]
        lo = [cq.Vector(*p) for p in P[n - 1:]]
        e_up = cq.Edge.makeSpline(up, tangents=[unit(P[1] - P[0]), t_le], parameters=par_u, scale=True)
        e_lo = cq.Edge.makeSpline(lo, tangents=[t_le, unit(P[-1] - P[-2])], parameters=par_l, scale=True)
        wires.append(cq.Wire.assembleEdges([e_up, e_lo, cq.Edge.makeLine(lo[-1], up[0])]))   # blunt TE segment
    solid = cq.Solid.makeLoft(wires, ruled=False)
    assert solid.isValid(), "loft not valid"

    tag = "swept" if swept else "unswept"
    # blade 1 at azimuth 180 deg (-x), as article Fig. 3a
    b1 = solid.rotate((0, 0, 0), (0, 0, 1), 180)
    cq.exporters.export(cq.Workplane().add(b1), str(outdir / f"blade_{tag}.step"))
    # skin only (FEA shell): lateral loft faces, without root/tip caps
    faces = b1.Faces()
    skin = [f for f in faces if f.geomType() != "PLANE"]
    cq.exporters.export(cq.Workplane().add(cq.Shell.makeShell(skin) if len(skin) > 1 else skin[0]),
                        str(outdir / f"blade_{tag}_skin.step"))
    rotor = [b1, b1.rotate((0, 0, 0), (0, 0, 1), -120), b1.rotate((0, 0, 0), (0, 0, 1), -240)]
    cq.exporters.export(cq.Workplane().add(cq.Compound.makeCompound(rotor)), str(outdir / f"rotor_{tag}.step"))

    bb = b1.BoundingBox()
    info = dict(tag=tag, volume_m3=b1.Volume() / 1e9, area_m2=sum(f.Area() for f in faces) / 1e6,
                n_faces=len(faces), face_types=[f.geomType() for f in faces],
                bbox_m=[bb.xmin / 1e3, bb.xmax / 1e3, bb.ymin / 1e3, bb.ymax / 1e3, bb.zmin / 1e3, bb.zmax / 1e3])
    return info


def plot(outdir):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    x = np.linspace(0, L, 400)
    fig, ax = plt.subplots(2, 2, figsize=(11, 7))
    ax[0, 0].plot(R_ROOT + x, chord(x)); ax[0, 0].set_ylabel("chord [m]")
    ax[0, 1].plot(R_ROOT + x, twist(x)); ax[0, 1].set_ylabel("twist [deg]")
    ax[1, 0].plot(R_ROOT + x, 100 * tc(x)); ax[1, 0].set_ylabel("t/c [%]")
    ax[1, 1].plot(R_ROOT + x, sweep(x, True)); ax[1, 1].set_ylabel("sweep offset y [m]")
    for a in ax.flat:
        a.axvspan(R_ROOT, R_ROOT + X_MAXC, color="0.85", zorder=0)
        a.set_xlabel("r [m]"); a.grid(alpha=.3)
    ax[0, 0].text(R_ROOT + 0.2, 1.0, "root: cylinder Ã˜1.8 m\nblended to NACA 4443", fontsize=8)
    fig.suptitle("Blade distributions (root blend x<5.1 m is assumed)")
    fig.tight_layout(); fig.savefig(outdir / "blade_distributions.png", dpi=130)

    fig, ax = plt.subplots(1, 2, figsize=(13, 5))
    for x in stations():
        X, Y = section_2d(x)
        ax[0].plot(X, Y, lw=.8)
    ax[0].set_aspect("equal"); ax[0].set_title("Sections in airfoil frame (twisted)"); ax[0].grid(alpha=.3)
    for swept, ls in [(False, "--"), (True, "-")]:
        for x in stations():
            P = section_3d(x, swept)
            ax[1].plot(P[:, 0], P[:, 1], ls, lw=.6, color="C0" if not swept else "C3")
    ax[1].set_aspect("equal"); ax[1].set_xlabel("r [m]"); ax[1].set_ylabel("y [m] (TE side +)")
    ax[1].set_title("Planform: unswept (blue --) vs swept (red)")
    fig.tight_layout(); fig.savefig(outdir / "blade_sections_planform.png", dpi=130)


if __name__ == "__main__":
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
    geo, figs = root / "geometry", root / "figures"
    plot(figs)
    out = [build(False, geo), build(True, geo)]
    (geo / "geometry_info.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))

