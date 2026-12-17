"""
Solver setup for the HAWT cases, run inside the fluent MCP namespace:
    exec(open(r"C:\\path\\to\\hawt-fsi\\scripts\\fluent_case_setup.py").read())
    setup_case(yaw_deg=0)

Article set-up (Thangavelu et al. 2021): steady RANS k-omega SST, whole domain in a rotating
reference frame, Omega = -1.338 rad/s about +z (clockwise seen from upwind), V = 10 m/s,
inlet + side wall = velocity inlet with the yawed velocity, outlet = pressure outlet,
blades = no-slip walls. Yaw about the vertical y axis: V = V(sin g, 0, -cos g).
"""
import math

V_INF = 10.0
OMEGA = 1.338          # rad/s, applied as -OMEGA about +z
RHO = 1.225
MU = 1.7894e-05


def _zones(kind):
    bc = solver.setup.boundary_conditions
    return {k: list(getattr(bc, k).keys()) for k in kind}


def setup_case(yaw_deg=0.0, blade_prefix="blade"):
    s = solver.setup
    s.general.solver.type = "pressure-based"
    s.models.viscous.model = "k-omega"
    s.models.viscous.k_omega_model = "sst"
    air = s.materials.fluid["air"]
    air.density.value = RHO
    air.viscosity.value = MU

    # whole fluid zone in a rotating reference frame (MRF/frame motion)
    for name in s.cell_zone_conditions.fluid.keys():
        cz = s.cell_zone_conditions.fluid[name]
        cz.reference_frame.frame_motion = True
        cz.reference_frame.reference_frame_axis_origin = [0.0, 0.0, 0.0]
        cz.reference_frame.reference_frame_axis_direction = [0.0, 0.0, 1.0]
        cz.reference_frame.mrf_omega.value = -OMEGA

    g = math.radians(yaw_deg)
    vx, vz = V_INF * math.sin(g), -V_INF * math.cos(g)
    bc = s.boundary_conditions
    # the farfield (cone side wall) becomes a velocity inlet as in the article
    for name in list(bc.pressure_far_field.keys()):
        bc.set_zone_type(zone_list=[name], new_type="velocity-inlet")
    for name in bc.velocity_inlet.keys():
        vi = bc.velocity_inlet[name]
        vi.momentum.velocity_specification_method = "Components"
        vi.momentum.reference_frame = "Absolute"
        vi.momentum.velocity_components = [vx, 0.0, vz]
        vi.turbulence.turbulence_specification = "Intensity and Viscosity Ratio"
        vi.turbulence.turbulent_intensity = 0.01
        vi.turbulence.turbulent_viscosity_ratio = 10
    for name in bc.pressure_outlet.keys():
        po = bc.pressure_outlet[name]
        po.turbulence.turbulence_specification = "Intensity and Viscosity Ratio"
        po.turbulence.backflow_turbulent_intensity = 0.01
        po.turbulence.backflow_turbulent_viscosity_ratio = 10
        po.momentum.prevent_reverse_flow = True
    walls = [w for w in bc.wall.keys() if w.startswith(blade_prefix)]

    # reports: torque about z (moment about origin, axis z) and thrust (force along -z)
    rd = solver.solution.report_definitions
    # report_output_type: the moment definition defaults to the COEFFICIENT (ref rho=1.225, V=A=L=1
    # -> value / 0.6125), the force one to the force in N
    rd.moment["torque-z"] = {"zones": walls, "mom_center": [0, 0, 0], "mom_axis": [0, 0, 1]}
    rd.moment["torque-z"].report_output_type = "Moment"
    rd.force["thrust"] = {"zones": walls, "force_vector": [0, 0, -1]}
    for n in ["torque-z", "thrust"]:
        solver.solution.monitor.report_files[n + "-rfile"] = {"report_defs": [n], "file_name": n + ".out"}
        solver.solution.monitor.report_plots[n + "-rplot"] = {"report_defs": [n]}

    m = solver.solution.methods
    m.p_v_coupling.flow_scheme = "Coupled"
    m.pseudo_time_method.formulation.coupled_solver = "global-time-step"
    return {"yaw": yaw_deg, "V": [vx, 0.0, vz], "walls": walls}


def fix_zone_names():
    """Meshing leaves suffixes (farfield:1, blade1-suction:1): strip them."""
    bc = solver.setup.boundary_conditions
    done = []
    for zt in ["pressure_far_field", "wall", "velocity_inlet", "pressure_outlet"]:
        for z in list(getattr(bc, zt).keys()):
            if ":" in z:
                solver.mesh.modify_zones.zone_name(zone_name=z, new_name=z.split(":")[0])
                done.append(z)
    return done


def new_case(tag, yaw_deg=0.0, case_path=None):
    """Fresh case on the loaded mesh: physics, robust first-order start (PTC factor 0.5),
    uniform initialisation in the absolute frame, per-case report files.
    Then: 150 it, set_second_order(), 300 it."""
    ren = fix_zone_names()
    info = setup_case(yaw_deg)
    solver.solution.report_definitions.moment["torque-z"].report_output_type = "Moment"
    m = solver.solution.methods
    m.spatial_discretization.discretization_scheme = {"mom": "first-order-upwind", "k": "first-order-upwind",
                                                      "omega": "first-order-upwind"}
    # robust start (the swept sector diverged at iteration ~9 with 0.5 and default k-omega relaxation):
    # node smoothing of the mesh, PTC factor 0.25, explicit relaxation k/omega 0.5, mu_t 0.8
    for _ in range(2):
        session.tui.mesh.repair_improve.improve_quality()
    solver.solution.run_calculation.pseudo_time_settings.time_step_method.time_step_size_scale_factor = 0.25
    solver.solution.controls.pseudo_time_explicit_relaxation_factor.global_dt_pseudo_relax = {
        "k": 0.5, "omega": 0.5, "turb-viscosity": 0.8}
    # the swept sector still diverged at it. ~120 (local k blow-up near the TE): damp cells with OQ < 0.1
    pmn = session.tui.solve.set.poor_mesh_numerics
    pmn.enable("yes")
    pmn.cell_quality_based("yes")
    pmn.set_quality_threshold(0.1)
    pmn.solution_and_quality_based("yes")
    g = math.radians(yaw_deg)
    ini = solver.solution.initialization
    ini.initialization_type = "standard"
    ini.reference_frame = "absolute"
    ini.defaults = {"x-velocity": V_INF * math.sin(g), "y-velocity": 0.0, "z-velocity": -V_INF * math.cos(g),
                    "k": 0.015, "omega": 1.0, "pressure": 0.0}
    ini.standard_initialize()
    set_report_files(tag)
    if case_path:
        solver.file.write(file_type="case", file_name=case_path)
    info.update(renamed=ren, tag=tag)
    return info


def set_second_order():
    solver.solution.methods.spatial_discretization.discretization_scheme = {
        "mom": "second-order-upwind", "k": "second-order-upwind", "omega": "second-order-upwind"}


def set_yaw(yaw_deg):
    """Change the inflow yaw on every velocity inlet (restart from the previous solution)."""
    g = math.radians(yaw_deg)
    bc = solver.setup.boundary_conditions
    for name in bc.velocity_inlet.keys():
        bc.velocity_inlet[name].momentum.velocity_components = [V_INF * math.sin(g), 0.0, -V_INF * math.cos(g)]
    return [V_INF * math.sin(g), 0.0, -V_INF * math.cos(g)]


def set_report_files(tag):
    """One torque / thrust history file per case: <tag>_torque-z.out, <tag>_thrust.out."""
    rf = solver.solution.monitor.report_files
    for n in ["torque-z", "thrust"]:
        rf[n + "-rfile"].file_name = "%s_%s.out" % (tag, n)
    return tag


FIG = r"C:\path\to\hawt-fsi\figures\cfd"


def chord_at(r):
    """Blade chord at radius r (blade_geometry.py: 3.3 m to x=5.1 m from the root, then -0.1 m/m)."""
    x = r - 1.45
    return 3.3 if x < 5.1 else 3.3 - 0.1 * (x - 5.1)


def _cam(pos, target, up, field=None):
    """camera.position/target/up_vector/field are RealLists: assign, don't call."""
    cam = solver.results.graphics.views.camera
    cam.position = list(pos)
    cam.target = list(target)
    cam.up_vector = list(up)
    if field:
        cam.field = list(field)


def _save(name):
    pic = solver.results.graphics.picture
    try:
        pic.use_window_resolution = False
        pic.x_resolution, pic.y_resolution = 1800, 1000
    except Exception:
        pass
    path = FIG + "\\" + name + ".png"
    pic.save_picture(file_name=path)
    return path


def _surf_plane(name, point, normal):
    ps = solver.results.surfaces.plane_surface
    if name not in ps.keys():
        ps[name] = {"method": "point-and-normal", "point": point, "normal": normal}
    return name


def save_cfd_figures(tag, blade="blade1", cuts=(-15.0, -25.0)):
    """Report figures for the current solution. Blade 1 lies along -x (r = -x)."""
    g = solver.results.graphics
    walls = [w for w in solver.setup.boundary_conditions.wall.keys() if w.startswith(blade)]
    out, errs = [], []

    def contour(name, field, surfaces, rng=None, node=True):
        g.contour[name] = {"field": field, "surfaces_list": surfaces, "node_values": node}
        c = g.contour[name]
        if rng:
            c.range_option.option = "auto-range-off"
            c.range_option.auto_range_off = {"minimum": rng[0], "maximum": rng[1]}
        c.display()

    jobs = []
    # 1-2 blade pressure, seen from upwind (+z, pressure side) and downwind (-z, suction side)
    planform = dict(target=[-16, 0, 0], up=[0, 1, 0], field=[33, 18.5])
    jobs.append(("p_blade_upwind", lambda: (contour("c-p", "pressure", walls, (-2000, 800)),
                                             _cam([-16, 0, 80], planform["target"], planform["up"], planform["field"]))))
    jobs.append(("p_blade_downwind", lambda: (contour("c-p", "pressure", walls, (-2000, 800)),
                                               _cam([-16, 0, -80], planform["target"], planform["up"], planform["field"]))))
    jobs.append(("yplus_blade", lambda: (contour("c-yp", "y-plus", walls, (0, 100), node=False),
                                          _cam([-16, 0, -80], planform["target"], planform["up"], planform["field"]))))
    # 3 sections normal to the blade axis (plane x = -r): relative velocity + mesh, centred on the chord
    for x in cuts:
        nm = _surf_plane("x%+.0f" % x, [x, 0, 0], [1, 0, 0])
        c = float(chord_at(-x))
        tgt, fld = [x, -0.2 * c, 0.0], [2.2 * c, 1.25 * c]
        jobs.append(("vrel_section_r%.0f" % -x, lambda nm=nm, x=x, tgt=tgt, fld=fld: (
            contour("c-vrel", "rel-velocity-magnitude", [nm], (0, 50)),  # auto range hit ~200 m/s (tip cap)
            _cam([x - 20, tgt[1], tgt[2]], tgt, [0, 0, 1], fld))))
        # mesh on a plane: default display is filled faces with no edges (blank picture) ->
        # edges on, faces off, edge_type all, manual black edge colour
        def _mesh_sec(nm=nm):
            g.mesh["m-sec"] = {"surfaces_list": [nm]}
            m = g.mesh["m-sec"]
            m.options.edges, m.options.faces = True, False
            m.edge_type.option = "all"
            m.coloring.option = "manual"
            m.coloring.manual.edges = "black"
            m.display()
        jobs.append(("mesh_section_r%.0f" % -x, lambda x=x, tgt=tgt, fld=fld, f=_mesh_sec: (
            f(), _cam([x - 20, tgt[1], tgt[2]], tgt, [0, 0, 1], fld))))
    # 4 wake on the plane through the axis and blade 1 (y = 0): absolute axial velocity
    nm = _surf_plane("y0", [0, 0, 0], [0, 1, 0])
    jobs.append(("wake_vz_y0", lambda: (contour("c-vz", "z-velocity", [nm], (-11, -5)),
                                        _cam([-40, -500, -90], [-40, 0, -90], [1, 0, 0], [290, 160]))))
    for name, fn in jobs:
        try:
            fn()
            out.append(_save("%s_%s" % (tag, name)))
        except Exception as e:
            errs.append("%s: %s" % (name, str(e)[:160]))
    return {"saved": out, "errors": errs}


def finish_case(tag, blade="blade1"):
    """Save case+data, export the FEA blade's wall loads, save the report figures."""
    base = CFD_DIR + "\\" + tag
    solver.file.write(file_type="case-data", file_name=base + ".cas.h5")
    walls = [w for w in solver.setup.boundary_conditions.wall.keys() if w.startswith(blade + "-")]
    export_blade_pressure(base + "_blade.csv", walls)
    figs = save_cfd_figures(tag, blade=blade)
    return {"saved": base + ".cas.h5", "csv": base + "_blade.csv", "figures": len(figs["saved"]), "fig_errors": figs["errors"]}


CFD_DIR = r"C:\path\to\hawt-fsi\cfd"


def export_blade_pressure(csv_path, walls=None):
    """ASCII export of x,y,z, pressure and wall shear on the blade walls (for the FEA mapping)."""
    bc = solver.setup.boundary_conditions
    walls = walls or [w for w in bc.wall.keys() if w.startswith("blade")]
    # NB: the argument is `quantities` (an unknown keyword is silently ignored -> coordinates only)
    solver.file.export.ascii(file_name=csv_path, surface_name_list=walls, delimiter="comma",
                             quantities=["pressure", "x-face-area", "y-face-area", "z-face-area",
                                         "x-wall-shear", "y-wall-shear", "z-wall-shear", "y-plus"],
                             location="cell-center")
    return csv_path



def mesh_figures(tag, blade="blade1", sector=True, per_angle=120.0, swept=False, only=None):
    """Report pictures of the mesh: blade surface mesh, cut planes (prism layers, poly-hexcore
    refinement), wake/domain plane, periodic plane. Edges black, faces off (see _mesh_sec note)."""
    g = solver.results.graphics
    bc = solver.setup.boundary_conditions
    walls = [w for w in bc.wall.keys() if w.startswith(blade)]
    out, errs = [], []

    def mesh(name, surfaces, faces=False):
        g.mesh[name] = {"surfaces_list": surfaces}
        m = g.mesh[name]
        m.options.edges, m.options.faces = True, faces
        m.edge_type.option = "all"
        m.coloring.option = "manual"
        m.coloring.manual.edges = "black"
        if faces:
            m.coloring.manual.faces = "light gray"
        m.display()

    for nm, pt, nrm in [("x-15", [-15, 0, 0], [1, 0, 0]), ("x-25", [-25, 0, 0], [1, 0, 0]),
                        ("x-7", [-7, 0, 0], [1, 0, 0]), ("y0", [0, 0, 0], [0, 1, 0])]:
        _surf_plane(nm, pt, nrm)
    pf = dict(target=[-16, 0, 0], up=[0, 1, 0], field=[33, 18.5])
    ytip = (-2.8 if swept else 0.0) - 0.2 * 0.9
    jobs = [
        ("mesh_blade_surface", lambda: (mesh("m-bl", walls, True), _cam([-16, 0, 80], pf["target"], pf["up"], pf["field"]))),
        # blade 1 moves toward +y: LE at y ~ +0.3c, TE at y ~ -0.7c; aft sweep offsets the tip by -2.8 m in y
        ("mesh_blade_tip", lambda: (mesh("m-bl", walls, True), _cam([-29, ytip + 25, 25], [-29.5, ytip, 0], [0, 0, 1], [6, 3.4]))),
        ("mesh_blade_root", lambda: (mesh("m-bl", walls, True), _cam([0, 25, 25], [-4, 0.5, 0], [0, 0, 1], [9, 5]))),
    ]
    for x in (15.0, 25.0, 7.0):
        nm = "x%+.0f" % -x
        c = float(chord_at(x))
        tgt, fld = [-x, -0.2 * c, 0.0], [2.2 * c, 1.25 * c]
        jobs.append(("mesh_section_r%.0f" % x, lambda nm=nm, x=x, tgt=tgt, fld=fld: (
            mesh("m-sec", [nm]), _cam([-x - 20, tgt[1], tgt[2]], tgt, [0, 0, 1], fld))))
    c15 = float(chord_at(15.0))
    # leading edge (airfoil frame: pitch axis at 30 % chord, LE toward -y) and trailing edge close-ups
    jobs.append(("mesh_le_r15", lambda: (mesh("m-sec", ["x-15"]),
                 _cam([-35, 0.27 * c15, 0.0], [-15, 0.27 * c15, 0.0], [0, 0, 1], [0.45, 0.25]))))
    jobs.append(("mesh_te_r15", lambda: (mesh("m-sec", ["x-15"]),
                 _cam([-35, -0.68 * c15, 0.0], [-15, -0.68 * c15, 0.0], [0, 0, 1], [0.6, 0.33]))))
    # plane through the axis and blade 1: refinement around the rotor, then the whole domain
    jobs.append(("mesh_y0_rotor", lambda: (mesh("m-y0", ["y0"]),
                 _cam([-16, -400, 0], [-16, 0, 0], [-1, 0, 0], [60, 34]))))
    jobs.append(("mesh_y0_domain", lambda: (mesh("m-y0", ["y0"]),
                 _cam([-75, -2000, -90], [-75, 0, -90], [-1, 0, 0], [600, 340]))))
    if sector:
        per = [z for z in bc.periodic.keys()][:1]
        a = math.radians(per_angle)
        tgt = [60 * math.cos(a), 60 * math.sin(a), -90]
        pos = [tgt[0] - 2000 * math.sin(a), tgt[1] + 2000 * math.cos(a), -90]
        jobs.append(("mesh_periodic", lambda: (mesh("m-per", per),
                     _cam(pos, tgt, [math.cos(a), math.sin(a), 0], [600, 340]))))
    for name, fn in jobs:
        if only and name not in only:
            continue
        try:
            fn()
            out.append(_save("%s_%s" % (tag, name)))
        except Exception as e:
            errs.append("%s: %s" % (name, str(e)[:160]))
    return {"saved": out, "errors": errs}
