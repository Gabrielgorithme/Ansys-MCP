# Mechanical script (IronPython, Mechanical scripting namespace), sent by fea_run.wbjn.
# The journal prepends: CASE = {...} with tag, thickness_m, loads_inp, omega, mesh_m, out_json.
import json
log = lambda s: open(CASE["log"], "a").write("  mech %s: %s\n" % (CASE["tag"], s))
ExtAPI.Application.ActiveUnitSystem = MechanicalUnitSystem.StandardMKS
analysis = Model.Analyses[0]

body = Model.Geometry.GetChildren(DataModelObjectCategory.Body, True)[0]
body.Thickness = Quantity(CASE["thickness_m"], "m")
body.Material = CASE["material"]

mesh = Model.Mesh
mesh.ElementSize = Quantity(CASE["mesh_m"], "m")
mesh.GenerateMesh()
log("mesh nodes %d elements %d" % (mesh.Nodes, mesh.Elements))

# root support: edges at the smallest radius (root flange r = 1.45 m)
gb = ExtAPI.DataModel.GeoData.Assemblies[0].Parts[0].Bodies[0]
rad = lambda e: (e.Centroid[0] ** 2 + e.Centroid[1] ** 2) ** 0.5
rmin = min(rad(e) for e in gb.Edges)
root_ids = [e.Id for e in gb.Edges if rad(e) < 1.02 * rmin]
sel = ExtAPI.SelectionManager.CreateSelectionInfo(SelectionTypeEnum.GeometryEntities)
sel.Ids = root_ids
fs = analysis.AddFixedSupport()
fs.Location = sel
log("root edges %s (r_min %.4f model units)" % (root_ids, rmin))

if CASE.get("omega"):
    rv = analysis.AddRotationalVelocity()
    rv.DefineBy = LoadDefineBy.Components
    rv.ZComponent.Output.DiscreteValues = [Quantity(CASE["omega"], "rad s^-1")]

if CASE.get("loads_inp"):
    cs = analysis.AddCommandSnippet()
    cs.Input = open(CASE["loads_inp"]).read()
    cs.Name = "FSI loads (Fluent)"

sol = analysis.Solution
td = sol.AddTotalDeformation()
dz = sol.AddDirectionalDeformation(); dz.NormalOrientation = NormalOrientationType.ZAxis
dy = sol.AddDirectionalDeformation(); dy.NormalOrientation = NormalOrientationType.YAxis
eq = sol.AddEquivalentStress()
rf = sol.AddForceReaction(); rf.BoundaryConditionSelection = fs
analysis.Solve(True)
v = lambda q: q.Value
res = {"tag": CASE["tag"], "thickness_m": CASE["thickness_m"], "nodes": mesh.Nodes, "elements": mesh.Elements,
       "total_def_max_m": v(td.Maximum), "dz_min_m": v(dz.Minimum), "dz_max_m": v(dz.Maximum),
       "dy_min_m": v(dy.Minimum), "dy_max_m": v(dy.Maximum),
       "seqv_max_Pa": v(eq.Maximum),
       "reaction_N": [v(rf.XAxis), v(rf.YAxis), v(rf.ZAxis)],
       "state": str(sol.Status)}
open(CASE["out_json"], "w").write(json.dumps(res, indent=1))

# figures for the report: mesh, total deformation, z deformation, von Mises (iso view + view along the rotor axis)
import os
figdir = r"C:\path\to\hawt-fsi\figures\fea"
if not os.path.isdir(figdir):
    os.makedirs(figdir)
try:
    st = Ansys.Mechanical.Graphics.GraphicsImageExportSettings()
    st.Resolution = GraphicsResolutionType.EnhancedResolution
    st.Background = GraphicsBackgroundType.White
    st.Capture = GraphicsCaptureType.ImageAndLegend
    st.Width = 1800
    st.Height = 1000
    shots = [(Model.Mesh, "mesh", ViewOrientationType.Iso), (td, "total_def", ViewOrientationType.Iso),
             (dz, "def_z_side", ViewOrientationType.Top), (eq, "vonmises", ViewOrientationType.Iso)]
    for obj, name, view in shots:
        obj.Activate()
        Graphics.Camera.SetSpecificViewOrientation(view)
        Graphics.Camera.SetFit()
        Graphics.ExportImage(os.path.join(figdir, "%s_%s.png" % (CASE["tag"], name)), GraphicsImageExportFormat.PNG, st)
    log("figures saved")
except Exception as e:
    log("figure export failed: %s" % e)
log("done %s" % json.dumps(res))
