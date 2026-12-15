"""Run one QGIS Processing algorithm inside a PyQGIS process and time the algorithm alone.

qgis_process spends about 1.5 s starting QGIS and loading its providers before any work, which
dominates small jobs. This runner starts QGIS the same way, then times only processing.run(),
so the benchmark can report QGIS both as a command (start-up included) and as the algorithm.

Usage: python qgis_inproc.py <algorithm> <params.json> <result.json>
Writes {"alg_elapsed": s, "alg_cpu": s, "init_elapsed": s} to result.json.
"""
import json
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

t0 = time.perf_counter()
from qgis.core import QgsApplication  # noqa: E402

app = QgsApplication([], False)
app.initQgis()
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
from qgis.analysis import QgsNativeAlgorithms  # noqa: E402

if not QgsApplication.processingRegistry().providerById("native"):
    QgsApplication.processingRegistry().addProvider(QgsNativeAlgorithms())
import processing  # noqa: E402

init = time.perf_counter() - t0

alg, params_path, result_path = sys.argv[1:4]
with open(params_path) as f:
    params = json.load(f)

c0 = time.process_time()
t1 = time.perf_counter()
processing.run(alg, params)
el = time.perf_counter() - t1
cpu = time.process_time() - c0

with open(result_path, "w") as f:
    json.dump({"alg_elapsed": el, "alg_cpu": cpu, "init_elapsed": init}, f)
app.exitQgis()
