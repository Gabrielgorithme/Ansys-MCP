import cadquery as cq, sys, glob, os
for f in sorted(glob.glob(sys.argv[1] + "/*.step")):
    s = cq.importers.importStep(f).val()
    print(os.path.basename(f), type(s).__name__, "valid=", s.isValid(), "solids=", len(s.Solids()), "faces=", len(s.Faces()), "area_m2=%.2f" % (s.Area()/1e6))
