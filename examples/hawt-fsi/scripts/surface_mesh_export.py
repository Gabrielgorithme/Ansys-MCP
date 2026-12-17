"""
Faceted boundary meshes for Fluent Meshing (watertight workflow, FileFormat="Mesh"), written
directly from the analytic blade definition -> no CAD tessellation step.

Writes geometry/fm_<full|sector>_<swept|unswept>.msh (Fluent ASCII boundary mesh, mm) with zones:
  inlet, outlet, farfield, [periodic-a, periodic-b], blade<n>-suction/-pressure/-root/-tip
Frame as in blade_geometry.py: axis z, wind -> -z, blade 1 at azimuth 180 deg, blades 2/3 at 60/300.
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import blade_geometry as bg  # noqa: E402

D = 61100.0
Z_IN, Z_OUT = 3 * D, -6 * D
R_IN, R_OUT = 1.5 * D, 2.5 * D
N_SIDE = 61            # points per airfoil side (cosine spacing -> fine LE/TE)
N_SPAN = 110           # spanwise stations (clustered at root and tip)


def radius(z):
    return R_OUT + (R_IN - R_OUT) * (z - Z_OUT) / (Z_IN - Z_OUT)


class Mesh:
    def __init__(self, tol=1e-3):   # mm; 0.5 mm merged upper/lower nodes next to the sharp TE
        self.nodes, self.key, self.zones, self.tol = [], {}, {}, tol

    def node(self, p):
        k = tuple(np.round(np.asarray(p) / self.tol).astype(np.int64))
        if k not in self.key:
            self.key[k] = len(self.nodes)
            self.nodes.append(np.asarray(p, float))
        return self.key[k]

    def face(self, zone, pts):
        ids = []
        for p in pts:
            i = self.node(p)
            if i not in ids:
                ids.append(i)
        if len(ids) >= 3:
            self.zones.setdefault(zone, []).append(ids)

    def write(self, path):
        nn = len(self.nodes)
        nf = sum(len(f) for f in self.zones.values())
        # Fluent .msh files are always SI: write metres (geometry is built in mm)
        L = ['(0 "boundary mesh from surface_mesh_export.py, units m")', "(2 3)",
             "(10 (0 1 %x 0 3))" % nn, "(10 (1 1 %x 1 3)(" % nn]
        L += ["%.9f %.9f %.9f" % tuple(p / 1000.0) for p in self.nodes]
        L += ["))", "(13 (0 1 %x 0))" % nf]
        first, zid, names = 1, 10, []
        for name, faces in self.zones.items():
            last = first + len(faces) - 1
            L.append("(13 (%x %x %x 3 0)(" % (zid, first, last))
            L += ["%x " % len(f) + " ".join("%x" % (i + 1) for i in f) + " 0 0" for f in faces]
            L.append("))")
            names.append("(45 (%d wall %s)())" % (zid, name))
            first, zid = last + 1, zid + 1
        L += names
        Path(path).write_text("\n".join(L) + "\n")
        return {k: len(v) for k, v in self.zones.items()}, nn


def span_stations():
    u = 0.5 * (1 - np.cos(np.linspace(0, np.pi, N_SPAN)))      # cluster root & tip
    xs = np.sort(np.concatenate([u * bg.L, [bg.X_CYL, bg.X_MAXC]]))
    return np.unique(np.round(xs, 6))


def blade_rings(swept):
    bg.N_SIDE = N_SIDE
    bg.naca4.__defaults__ = (0.04, 0.4, N_SIDE)      # defaults were bound at import time
    bg.circle_like.__defaults__ = (N_SIDE,)
    rings = []
    for x in span_stations():
        P = bg.section_3d(x, swept) * 1000.0     # TE -> upper -> LE -> lower -> TE
        rings.append(P)                          # blunt TE: upper and lower TE points are distinct
    return np.array(rings)                       # (n_span, M, 3), M = 2N-2


def add_blade(m, rings, az_deg, name):
    a = np.radians(az_deg)
    R = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
    G = rings @ R.T
    ns, M, _ = G.shape
    n = N_SIDE
    for j in range(ns - 1):
        for i in range(M):
            i2 = (i + 1) % M
            zone = f"{name}-suction" if i < n - 1 else (f"{name}-pressure" if i < M - 1 else f"{name}-te")
            m.face(zone, [G[j, i], G[j, i2], G[j + 1, i2], G[j + 1, i]])
    partner = lambda k: 2 * n - 2 - k                                       # lower point with the same x/c
    for j, cap in [(0, "root"), (ns - 1, "tip")]:
        for k in range(n - 1):
            m.face(f"{name}-{cap}", [G[j, k], G[j, k + 1], G[j, partner(k + 1)], G[j, partner(k)]])


def add_outer(m, sector):
    th0, th1 = (np.radians(120), np.radians(240)) if sector else (0.0, 2 * np.pi)
    nth = 25 if sector else 73
    th = np.linspace(th0, th1, nth)
    if not sector:
        th = th[:-1]
    nz, nr = 45, 18
    zs = Z_OUT + (Z_IN - Z_OUT) * np.linspace(0, 1, nz)
    s = np.linspace(0, 1, nr) ** 1.3
    P = lambda r, t, z: (r * np.cos(t), r * np.sin(t), z)
    ntt = len(th) if not sector else len(th) - 1
    for k in range(ntt):
        t0, t1 = th[k], th[(k + 1) % len(th)]
        for i in range(nz - 1):     # cone
            m.face("farfield", [P(radius(zs[i]), t0, zs[i]), P(radius(zs[i]), t1, zs[i]),
                                P(radius(zs[i + 1]), t1, zs[i + 1]), P(radius(zs[i + 1]), t0, zs[i + 1])])
        for nm, z in [("inlet", Z_IN), ("outlet", Z_OUT)]:
            for i in range(nr - 1):
                r0, r1 = s[i] * radius(z), s[i + 1] * radius(z)
                m.face(nm, [P(r0, t0, z), P(r1, t0, z), P(r1, t1, z), P(r0, t1, z)])
    if sector:
        for nm, t in [("periodic-a", th0), ("periodic-b", th1)]:
            for i in range(nz - 1):
                for j in range(nr - 1):
                    z0, z1 = zs[i], zs[i + 1]
                    m.face(nm, [P(s[j] * radius(z0), t, z0), P(s[j + 1] * radius(z0), t, z0),
                                P(s[j + 1] * radius(z1), t, z1), P(s[j] * radius(z1), t, z1)])


if __name__ == "__main__":
    geo = Path(sys.argv[1]) / "geometry"
    for swept in (False, True):
        tag = "swept" if swept else "unswept"
        rings = blade_rings(swept)
        for kind in ("full", "sector"):
            m = Mesh()
            add_outer(m, kind == "sector")
            add_blade(m, rings, 180, "blade1")
            if kind == "full":
                add_blade(m, rings, 60, "blade2")
                add_blade(m, rings, 300, "blade3")
            counts, nn = m.write(geo / f"fm_{kind}_{tag}.msh")
            print(f"fm_{kind}_{tag}.msh nodes={nn}", counts)

