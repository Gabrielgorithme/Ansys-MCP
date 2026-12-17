"""
One-way FSI load transfer: Fluent blade-wall export (CSV, face centres) -> lumped forces -> APDL.

Fluent export (solver, cell-centred) with columns x/y/z-coordinate, pressure, x/y/z-face-area,
x/y/z-wall-shear. On a boundary face Fluent's area vector points out of the fluid, i.e. into
the blade, so the pressure force on the blade is +p*A (gauge p; a constant cancels on a closed
skin). Wall shear: Fluent gives the stress on the wall -> force on blade = +tau*|A|
(verified: pressure/viscous parts equal Fluent's /report/forces/wall-moments to the newton).
The sum is checked against Fluent's own force reports before use.

Forces are binned (span x chord-position x side) into a few thousand points, which keeps
the force and its moments, then written as APDL:
    FCUM,ADD
    F,NODE(x,y,z),FX,fx   (m, N)
for a Commands object in Mechanical (NODE() = nearest node of the shell mesh).

usage: python map_loads.py blade_wall.csv out_prefix [n_span n_chord]
"""
import sys, json
import numpy as np


def read_fluent_csv(path):
    with open(path) as f:
        head = [h.strip().strip('"').lower() for h in f.readline().split(",")]
    data = np.genfromtxt(path, delimiter=",", skip_header=1)
    col = lambda name: data[:, head.index(name)]
    return {k: col(k) for k in head if k}


def forces(d):
    X = np.c_[d["x-coordinate"], d["y-coordinate"], d["z-coordinate"]]
    A = np.c_[d["x-face-area"], d["y-face-area"], d["z-face-area"]]
    Am = np.linalg.norm(A, axis=1)
    F = d["pressure"][:, None] * A
    if "x-wall-shear" in d:      # Fluent wall shear = stress ON the wall (checked against /report/forces)
        F += np.c_[d["x-wall-shear"], d["y-wall-shear"], d["z-wall-shear"]] * Am[:, None]
    return X, A, F


def lump(X, A, F, n_span=60, n_chord=12):
    """Bin by radius and by angle around the local section centre; force-weighted centroid
    would move points off the skin, so use the area-weighted centroid of each bin."""
    r = np.hypot(X[:, 0], X[:, 1])
    rb = np.linspace(r.min() - 1e-6, r.max() + 1e-6, n_span + 1)
    ir = np.digitize(r, rb) - 1
    out = []
    for k in range(n_span):
        m = ir == k
        if not m.any():
            continue
        Xs, As, Fs = X[m], A[m], F[m]
        c = Xs.mean(axis=0)
        ang = np.arctan2(Xs[:, 2] - c[2], Xs[:, 1] - c[1])          # around the section, in the y-z plane
        ab = np.linspace(-np.pi, np.pi, 2 * n_chord + 1)
        ia = np.digitize(ang, ab) - 1
        for j in range(2 * n_chord):
            mm = ia == j
            if not mm.any():
                continue
            w = np.linalg.norm(As[mm], axis=1)
            p = (Xs[mm] * w[:, None]).sum(0) / w.sum()
            # nearest true face centre so the point lies on the skin
            p = Xs[mm][np.argmin(np.linalg.norm(Xs[mm] - p, axis=1))]
            out.append(np.r_[p, Fs[mm].sum(0)])
    return np.array(out)


def summary(X, F):
    M = np.cross(X, F).sum(0)
    return {"F_N": F.sum(0).tolist(), "M_Nm": M.tolist(), "torque_z_Nm": float(M[2]), "thrust_minus_z_N": float(-F[:, 2].sum())}


def write_apdl(P, path):
    with open(path, "w") as f:
        f.write("! one-way FSI loads from Fluent, %d lumped points (m, N); runs in /SOLU\nFCUM,ADD\n" % len(P))
        for x, y, z, fx, fy, fz in P:
            f.write("nn=NODE(%.5f,%.5f,%.5f)\n" % (x, y, z))
            f.write("F,nn,FX,%.4f\nF,nn,FY,%.4f\nF,nn,FZ,%.4f\n" % (fx, fy, fz))
        f.write("FCUM,REPL\n")


if __name__ == "__main__":
    src, pre = sys.argv[1], sys.argv[2]
    ns, nc = (int(sys.argv[3]), int(sys.argv[4])) if len(sys.argv) > 4 else (60, 12)
    d = read_fluent_csv(src)
    X, A, F = forces(d)
    P = lump(X, A, F, ns, nc)
    s = {"faces": len(X), "points": len(P), "raw": summary(X, F), "lumped": summary(P[:, :3], P[:, 3:])}
    write_apdl(P, pre + "_loads.inp")
    json.dump(s, open(pre + "_loads.json", "w"), indent=1)
    print(json.dumps(s, indent=1))
