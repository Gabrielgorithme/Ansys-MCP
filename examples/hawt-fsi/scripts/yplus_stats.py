"""y+ statistics of a Fluent blade-wall CSV export: python yplus_stats.py file.csv"""
import sys
import numpy as np

path = sys.argv[1]
head = [c.strip().strip('"') for c in open(path).readline().split(",")]
print(head)
d = np.genfromtxt(path, delimiter=",", skip_header=1)
yp = d[:, head.index("y-plus")]
p5, p50, p95 = np.percentile(yp, [5, 50, 95])
print("faces %d  y+ mean %.1f  p5 %.1f  p50 %.1f  p95 %.1f  max %.1f" % (len(yp), yp.mean(), p5, p50, p95, yp.max()))
