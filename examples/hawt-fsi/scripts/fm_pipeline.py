"""
Fluent Meshing watertight pipeline for the HAWT boundary meshes (geometry/fm_*.msh), run in the
fluent MCP meshing namespace:
    exec(open(r"C:\\path\\to\\hawt-fsi\\scripts\\fm_pipeline.py").read())
    info = mesh_case("fm_sector_unswept.msh", n_blades=1, periodic=True, out="sector_unswept_v2.msh.h5")
Sizes in mm (display units); the .msh files are in metres.
"""
import time

GEO = r"C:\path\to\hawt-fsi\geometry"
CFD = r"C:\path\to\hawt-fsi\cfd"
BLADE_PARTS = ["suction", "pressure", "te", "root", "tip"]


def mesh_case(msh, n_blades, periodic, out, boi=100, mn=30, mx=12000,
              first_h=0.5, n_layers=14, rate=1.25, te_size=None):
    """te_size [mm]: extra face sizing on the blunt trailing-edge strips (fine mesh of the
    sensitivity study; the 100 mm faces next to the 9 mm TE strip give the worst cells)."""
    t = {}
    mu = session.meshing_utilities
    try:
        session.tui.objects.delete_all()        # "menu not found" in a fresh session: nothing to delete
    except Exception:
        pass
    workflow.InitializeWorkflow(WorkflowType="Watertight Geometry")
    ig = workflow.TaskObject["Import Geometry"]
    ig.Arguments.set_state({"FileFormat": "Mesh", "MeshFileName": GEO + "\\" + msh, "LengthUnit": "mm"})
    t0 = time.time(); ig.Execute(); t["import"] = round(time.time() - t0, 1)

    blades = ["blade%d" % (i + 1) for i in range(n_blades)]
    objs = ["origin-farfield"] + ["origin-%s-suction" % b for b in blades]
    for o in objs:
        session.tui.objects.labels.remove_all_labels_on_zones(o, "*")
        session.tui.objects.labels.create_label_per_zone(o, "*")
    blade_labels = ["%s-%s" % (b, p) for b in blades for p in BLADE_PARTS]

    ls = workflow.TaskObject["Add Local Sizing"]
    ls.Arguments.set_state({"AddChild": "yes", "BOIControlName": "blades", "BOIFaceLabelList": blade_labels,
                            "BOISize": boi, "BOIGrowthRate": 1.15, "BOIExecution": "Face Size"})
    ls.AddChildAndUpdate()
    if te_size:
        ls.Arguments.set_state({"AddChild": "yes", "BOIControlName": "te", "BOIFaceLabelList": ["%s-te" % b for b in blades],
                                "BOISize": te_size, "BOIGrowthRate": 1.15, "BOIExecution": "Face Size"})
        ls.AddChildAndUpdate()
    sm = workflow.TaskObject["Generate the Surface Mesh"]
    sm.Arguments.set_state({"CFDSurfaceMeshControls": {"MinSize": mn, "MaxSize": mx, "GrowthRate": 1.2,
                                                       "SizeFunctions": "Curvature", "CurvatureNormalAngle": 15}})
    t0 = time.time(); sm.Execute(); t["surface"] = round(time.time() - t0, 1)

    dg = workflow.TaskObject["Describe Geometry"]
    dg.Arguments.set_state({"SetupType": "The geometry consists of both fluid and solid regions and/or voids",
                            "WallToInternal": "No", "InvokeShareTopology": "No", "Multizone": "No"})
    dg.Execute()
    if periodic:
        dg.InsertNextTask(CommandName="SetUpPeriodicBoundaries")
        p = workflow.TaskObject["Set Up Periodic Boundaries"]
        p.Arguments.set_state({"Type": "Rotational", "Method": "Automatic - pick both sides", "PeriodicityAngle": 120.0,
                               "SelectionType": "label", "LabelList": ["periodic-a", "periodic-b"],
                               "LCSOrigin": {"OriginX": 0.0, "OriginY": 0.0, "OriginZ": 0.0},
                               "LCSVector": {"VectorX": 0.0, "VectorY": 0.0, "VectorZ": 1.0},
                               "MeshObject": "origin-farfield", "RemeshBoundariesOption": "auto"})
        p.Execute()

    ur = workflow.TaskObject["Update Regions"]
    old = ["%s-suction" % b for b in blades] + ["farfield"]
    ur.Arguments.set_state({"OldRegionNameList": old, "RegionNameList": ["%s-solid" % b for b in blades] + ["fluid"],
                            "OldRegionTypeList": ["solid"] * n_blades + ["fluid"],
                            "RegionTypeList": ["dead"] * n_blades + ["fluid"]})
    ur.Execute()

    bl = workflow.TaskObject["Add Boundary Layers"]
    bl.Arguments.set_state({"AddChild": "yes", "BLControlName": "blade-prisms", "OffsetMethodType": "uniform",
                            "NumberOfLayers": n_layers, "FirstHeight": first_h, "Rate": rate})
    bl.AddChildAndUpdate()

    vm = workflow.TaskObject["Generate the Volume Mesh"]
    vm.Arguments.set_state({"VolumeFill": "poly-hexcore", "VolumeFillControls": {"HexMaxCellLength": mx, "GrowthRate": 1.2}})
    t0 = time.time(); vm.Execute(); t["volume"] = round(time.time() - t0, 1)

    session.tui.file.write_mesh(CFD + "\\" + out)
    # quality + size to a transcript (TUI output does not come back through the MCP in meshing mode)
    rep = CFD + "\\" + out.replace(".msh.h5", "_quality.txt")
    import os
    if os.path.exists(rep):                     # an existing file makes start-transcript prompt
        os.remove(rep)
    session.tui.file.start_transcript(rep.replace("\\", "/"))
    session.tui.mesh.check_quality()
    session.tui.report.mesh_size()
    session.tui.file.stop_transcript()
    t["report"] = rep
    return t
