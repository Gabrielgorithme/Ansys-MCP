"""
Fluid domains for Fluent (mm):
  full rotor : conical frustum (dia 3D inlet at z=+3D, dia 5D outlet at z=-6D, length 9D) minus the 3 blades
  sector     : 120 deg wedge of the same frustum (azimuth 120..240 deg, blade 1 at 180 deg) minus blade 1
D = 2*(1.45+29.1) = 61.1 m (article's '31.1 m' is inconsistent with its own TSR).
"""
import json
import sys
from pathlib import Path

import cadquery as cq
import numpy as np

D = 61100.0
Z_IN, Z_OUT = 3 * D, -6 * D
R_IN, R_OUT = 1.5 * D, 2.5 * D


def frustum():
    return cq.Solid.makeCone(R_OUT, R_IN, Z_IN - Z_OUT, cq.Vector(0, 0, Z_OUT), cq.Vector(0, 0, 1))


def wedge(a0=120.0, a1=240.0):
    Rbig = 4 * D
    pts = [(0, 0)] + [(Rbig * np.cos(np.radians(a)), Rbig * np.sin(np.radians(a))) for a in np.linspace(a0, a1, 7)]
    return (cq.Workplane("XY").workplane(offset=Z_OUT - 1000).polyline(pts).close()
            .extrude(Z_IN - Z_OUT + 2000).val())


def classify(f, sector):
    """Name a domain face from its geometry: inlet/outlet/farfield/periodic-a/b/blade<n>."""
    c = f.Center()
    if f.geomType() == "CONE":
        return "farfield"
    if f.geomType() == "PLANE" and abs(c.z - Z_IN) < 1:
        return "inlet"
    if f.geomType() == "PLANE" and abs(c.z - Z_OUT) < 1:
        return "outlet"
    if f.geomType() == "PLANE" and f.Area() > 1e9:   # > 1000 m2: periodic planes of the sector
        return "periodic-a" if c.y > 0 else "periodic-b"
    az = np.degrees(np.arctan2(c.y, c.x)) % 360      # blade faces: by azimuth of centroid
    n = {180: 1, 60: 2, 300: 3}[min((180, 60, 300), key=lambda a: min(abs(az - a), 360 - abs(az - a)))]
    return f"blade{n}"


def face_names(s, sector):
    """Name per face, in s.Faces() order (= Fluent zone order origin-<part>-solid, .1, .2 ...).
    Blade faces: <blade>-suction (downwind, lower z), -pressure, -root, -tip."""
    faces = s.Faces()
    base = [classify(f, sector) for f in faces]
    out = list(base)
    for b in sorted({n for n in base if n.startswith("blade")}):
        idx = [i for i, n in enumerate(base) if n == b]
        curved = [i for i in idx if faces[i].geomType() != "PLANE"]
        planes = sorted([i for i in idx if faces[i].geomType() == "PLANE"], key=lambda i: faces[i].Center().Length)
        te = min(curved, key=lambda i: faces[i].Area())          # blunt trailing-edge strip
        out[te] = f"{b}-te"
        for i, suf in zip(sorted([i for i in curved if i != te], key=lambda i: faces[i].Center().z),
                          ["suction", "pressure"]):
            out[i] = f"{b}-{suf}"
        for i, suf in zip(planes, ["root", "tip"]):
            out[i] = f"{b}-{suf}"
    return out


def export_named(s, path, sector):
    names = face_names(s, sector)
    assy = cq.Assembly(name="domain")
    assy.add(s, name="fluid")
    for f, nm in zip(s.Faces(), names):
        assy.addSubshape(f, name=nm)   # Fluent ignores these, kept for other tools
    assy.export(str(path))
    zones = ["origin-fluid-solid"] + [f"origin-fluid-solid.{i}" for i in range(1, len(names))]
    return dict(zip(zones, names))


def faces_info(s):
    out = []
    for f in s.Faces():
        c = f.Center()
        out.append(dict(type=f.geomType(), area_m2=round(f.Area() / 1e6, 3), center_m=[round(c.x / 1e3, 2), round(c.y / 1e3, 2), round(c.z / 1e3, 2)]))
    return out


if __name__ == "__main__":
    root = Path(sys.argv[1])
    geo = root / "geometry"
    info = {}
    for tag in ["unswept", "swept"]:
        rotor = cq.importers.importStep(str(geo / f"rotor_{tag}.step")).val()
        blade = cq.importers.importStep(str(geo / f"blade_{tag}.step")).val()
        full = frustum().cut(rotor)
        sec = frustum().intersect(wedge()).cut(blade)
        for name, s in [(f"domain_full_{tag}", full), (f"domain_sector_{tag}", sec)]:
            s = s.clean()
            assert s.isValid(), name
            named = export_named(s, geo / f"{name}.step", "sector" in name)
            info[name] = dict(volume_m3=round(s.Volume() / 1e9, 1), n_solids=len(s.Solids()), named=named, faces=faces_info(s))
    (geo / "domain_info.json").write_text(json.dumps(info, indent=1))
    (geo / "domain_zone_labels.json").write_text(json.dumps({k: v["named"] for k, v in info.items()}, indent=1))
    for k, v in info.items():
        print(k, v["volume_m3"], "m3, solids", v["n_solids"], "named faces", v["named"])

