import sys; sys.path.insert(0, r"C:\path\to\hawt-fsi\scripts")
import numpy as np, cadquery as cq
import blade_geometry as bg
s = cq.importers.importStep(r"C:\path\to\hawt-fsi\geometry\blade_unswept.step").val().rotate((0,0,0),(0,0,1),180)
worst = []
for x in bg.stations()[::3]:
    xm = 0.5 * (x + min(x + 1.2, bg.L))  # between stations too
    for xx in (x, xm):
        P = bg.section_3d(xx, False) * 1000
        d = [s.distance(cq.Vertex.makeVertex(*p)) for p in P[::3]]
        worst.append((round(float(xx), 2), round(max(d), 1)))
print("max point-to-surface distance [mm] per station:", worst)
