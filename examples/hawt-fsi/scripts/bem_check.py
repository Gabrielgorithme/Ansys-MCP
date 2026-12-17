"""
Order-of-magnitude BEM check for the article blade (unswept, 0 deg yaw, V=10 m/s, Omega=1.338 rad/s).
Polars are analytical approximations of NACA 44xx (no XFOIL): linear lift with thickness-dependent
stall, Viterna-like flat-plate post-stall. Only meant to catch a wrong twist/rotation sign or a
geometry error before spending hours of CFD.
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from blade_geometry import L, R_ROOT, X_MAXC, X_CYL, chord, twist, tc  # noqa: E402

RHO, V, OMEGA, B = 1.225, 10.0, 1.338, 3
R = R_ROOT + L


def polar(alpha_deg, t):
    a = np.radians(alpha_deg)
    a0 = np.radians(-4.0)
    a_st = np.radians(14.0 - 18.0 * (t - 0.12))          # 14 deg at 12 %, ~8.5 deg at 43 %
    cd0 = 0.008 + 0.06 * (t - 0.12)
    cl_lin = 2 * np.pi * 0.95 * (a - a0)
    cl_fp, cd_fp = 1.1 * np.sin(2 * a), 1.3 * np.sin(a) ** 2 + cd0
    if a <= a_st:
        return cl_lin, cd0 + 0.01 * (a / a_st) ** 2
    # blend to flat plate over 6 deg
    w = min(1.0, (a - a_st) / np.radians(6))
    cl_st = 2 * np.pi * 0.95 * (a_st - a0)
    return (1 - w) * cl_st * 0.85 + w * cl_fp, cd_fp


def bem(n=60):
    xs = np.linspace(0, L, n + 1)
    xm = 0.5 * (xs[1:] + xs[:-1]); dr = np.diff(xs)
    dQ = np.zeros_like(xm); dT = np.zeros_like(xm); alph = np.zeros_like(xm)
    for i, x in enumerate(xm):
        r = R_ROOT + x
        c = float(chord(x)) if x >= X_CYL else 1.8
        sig = B * c / (2 * np.pi * r)
        a, ap = 0.3, 0.0
        for _ in range(300):
            phi = np.arctan2(V * (1 - a), OMEGA * r * (1 + ap))
            if x < X_CYL:
                cl, cd = 0.0, 1.0
            else:
                al = np.degrees(phi) - float(twist(x))
                cl, cd = polar(al, float(tc(x)))
                if x < X_MAXC:  # crude root blend penalty
                    w = (x - X_CYL) / (X_MAXC - X_CYL)
                    cl, cd = w * cl, (1 - w) * 1.0 + w * cd
            cn = cl * np.cos(phi) + cd * np.sin(phi)
            ct = cl * np.sin(phi) - cd * np.cos(phi)
            f_tip = B / 2 * (R - r) / (r * np.sin(phi) + 1e-9)
            F = max(2 / np.pi * np.arccos(np.exp(-f_tip)), 1e-3)
            K = 4 * F * np.sin(phi) ** 2 / (sig * cn + 1e-12)
            a_new = 1 / (K + 1)
            if a_new > 0.4:  # Glauert/Buhl
                CT = sig * (1 - a) ** 2 * cn / np.sin(phi) ** 2
                a_new = 0.143 + np.sqrt(max(0.0203 - 0.6427 * (0.889 - CT / F), 0)) if CT / F > 0.96 else a_new
            ap_new = 1 / (4 * F * np.sin(phi) * np.cos(phi) / (sig * ct + 1e-12) - 1)
            a, ap = 0.5 * a + 0.5 * a_new, 0.5 * ap + 0.5 * np.clip(ap_new, -0.5, 0.5)
        W2 = (V * (1 - a)) ** 2 + (OMEGA * r * (1 + ap)) ** 2
        dQ[i] = B * 0.5 * RHO * W2 * c * ct * r * dr[i]
        dT[i] = B * 0.5 * RHO * W2 * c * cn * dr[i]
        alph[i] = np.degrees(phi) - float(twist(x))
    return xm + R_ROOT, dQ, dT, alph


if __name__ == "__main__":
    r, dQ, dT, al = bem()
    Q, T = dQ.sum(), dT.sum()
    P = Q * OMEGA
    Pw = 0.5 * RHO * np.pi * R**2 * V**3
    print(f"R = {R:.2f} m, TSR = {OMEGA*R/V:.3f}")
    print(f"BEM rotor torque = {Q/1e3:.1f} kNm, power = {P/1e3:.1f} kW, Cp = {P/Pw:.3f}, thrust = {T/1e3:.1f} kN")
    print("article CFD: 211.97 kNm / 283.6 kW (unswept 0 deg); Dai et al. ~870 kW")
    for ri, a in zip(r[::6], al[::6]):
        print(f"  r = {ri:5.1f} m  AoA = {a:5.1f} deg")
    if len(sys.argv) > 1:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(1, 2, figsize=(11, 4))
        ax[0].plot(r, dQ / np.diff(np.linspace(0, L, len(r) + 1)) / 1e3); ax[0].set_ylabel("dQ/dr [kNm/m]")
        ax[1].plot(r, al); ax[1].set_ylabel("AoA [deg]")
        for a in ax: a.set_xlabel("r [m]"); a.grid(alpha=.3)
        fig.suptitle(f"BEM check, unswept, 0 deg yaw: P = {P/1e3:.0f} kW (article CFD 284 kW)")
        fig.tight_layout(); fig.savefig(Path(sys.argv[1]) / "bem_check.png", dpi=130)
