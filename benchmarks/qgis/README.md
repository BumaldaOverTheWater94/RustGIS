# RustGIS x QGIS benchmark

A reproducible benchmark of `rustgis-cli` against QGIS, built from the tests that published
**QGIS x ArcGIS Pro** comparisons use, so RustGIS is measured on the jobs people already compare
desktop GIS programs on. It runs the same job in both programs on the same files, writes each
result to a file, checks that the two results agree, and records elapsed time, CPU time and peak
memory.

Results from one run are in [RESULTS.md](RESULTS.md). This is a starting point, not a verdict:
see [Limits](#limits).

## Where the tests come from

Published QGIS x ArcGIS comparisons are few and mostly informal. What they test, and how this
benchmark adapts it:

| Source | What it compared | Adapted here as |
|---|---|---|
| Dębicka & Szombara (2018), *Comparative analysis of ArcGIS and QGIS in terms of the transformations' runtime*, Geoinformatica Polonica ([DOI 10.4467/21995923GP.18.009.9639](https://doi.org/10.4467/21995923GP.18.009.9639)) | Buffer, convex hull and intersection on growing layers, up to 2.24 M points (ArcGIS 10.5.1 x QGIS 2.18; buffer of the largest layer: 24.2 min x 3.1 min) | `buffer_10k/100k/1m`, `convexhull_10k/100k`, `intersect_10k/100k` |
| Don Meltz (2012), [ArcGIS–QGIS faceoff](https://www.donmeltz.com/arcgisqgis-faceoff/) and [rematch](https://www.donmeltz.com/arcgis-vs-qgis-clipping-contest-rematch/); M. Neteler, [rematch revisited](https://neteler.org/blog/arcgis-vs-qgis-etc-clipping-contest-rematch-revisited/) | Clip a 1.3 GB contour shapefile by a polygon | `clip_contours` (642k contour lines by a 2,000-vertex polygon), `contour_dem` |
| GIS Geography, [35 differences between ArcGIS Pro and QGIS 3](https://gisgeography.com/arcgis-pro-vs-qgis-3/) | Speed test: buffer 16,000 points (ArcGIS Pro 3.35 s x QGIS 1.40 s), IDW, composite bands | `buffer_10k`, `idw_1k` |
| xyHt (2015), [QGIS v ArcGIS: the rematch](https://www.xyht.com/spatial-itgis/qgis-v-arcgis-rematch/) | Time to load a project and to export a map | `startup`, `io_fgb_*`, `render_100k` |
| Esri, [Pairwise overlay tools](https://pro.arcgis.com/en/pro-app/latest/tool-reference/analysis/comparison-of-classic-overlay-tools-to-pairwise-overlay-tools.htm) and [parallel geoprocessing](https://www.esri.com/arcgis-blog/products/analytics/analytics/parallel-geoprocessing-in-arcgis-pro) | Dissolve, buffer, intersect, classic x parallel pairwise | `dissolve_10k/100k` |
| Cartolab, desktop GIS comparison (QGIS, gvSIG, ArcGIS) | Buffer, clip, union, intersect, reproject | `union_10k`, `reproject_10k/100k` |
| [geofileops/geobenchmark](https://github.com/geofileops/geobenchmark) | Vector IO, overlays, zonal statistics over 5,000 polygons | `io_fgb_*`, `zonal_stats` (5,711 hexagons) |
| Geoawesome (2026), RustGIS 0.4 x QGIS 3.34, tracked in [RustGIS#1227](https://github.com/opengeos/RustGIS/issues/1227) | Start-up, buffer 100k points, slope, drawing, IDW | `startup`, `buffer_100k`, `slope_dem`, `render_100k`, `idw_1k` |
| [RustGIS#1111](https://github.com/opengeos/RustGIS/issues/1111), [#4678](https://github.com/opengeos/RustGIS/issues/4678) | Hillshade, Summarize Within, Intersect and drawing on 3.2 M buildings; a two-core laptop budget | `hillshade_dem`, `countpoints_*`, `--profile laptop` |

## The data

Synthetic and seeded, so anyone gets the same bytes (`scripts/make_data.py`). Everything is in
SIRGAS 2000 / UTM 23S (EPSG:31983) over a 100 km square:

| File | What | Size |
|---|---|---|
| `dem.tif` | Smooth mountainous surface, 600–1,300 m, Float32, Deflate | 4,000 x 4,000 cells at 25 m (16 M) |
| `points_{1k,10k,100k,1m}.gpkg` | Random points with `value` (the DEM height plus noise) and `cls` | 1k to 1 M |
| `parcels_{10k,100k}.gpkg` | Jittered grid of parcels with shared, wiggly edges (topologically clean), `zone` per 20 x 20 block, 17 vertices each | 10,000 and 99,856 |
| `hex_5k.gpkg` | Hexagons of 830 m radius | 5,711 |
| `clip_area.gpkg` | One irregular "municipality", 2,000 vertices, ~35% of the square | 1 |
| `contours.gpkg` | Contours every 5 m from the DEM (GDAL) | 641,957 lines, 285 MB |

## What is measured

- **Elapsed time, CPU time (user + system) and peak memory (max RSS)** of each run, from the
  kernel's accounting of the process (`os.wait4`), children included. CPU time shows how much of
  a speed-up comes from using more cores.
- **QGIS twice in one run:** the whole process, and the algorithm alone. Starting QGIS and its
  providers costs about 1.2–1.5 s before any work, which dominates small jobs. Each QGIS run starts
  PyQGIS, then times `processing.run()` (`scripts/qgis_inproc.py`). The "QGIS algorithm" column is
  the fairest comparison for QGIS; RustGIS's column always includes its own start-up (about 0.04 s).
  `--qgis-mode process` uses `qgis_process` instead.
- **Both read and write files.** Every job reads its inputs from GeoPackage or GeoTIFF and writes
  its output to a file, as in the QGIS x ArcGIS comparisons.
- **Median of 3 runs after 1 warm-up** (the warm-up fills the file cache), with min and max kept
  in `results.json`.
- **The results are compared** (`scripts/verify.py`): feature count, total area or length, vertex
  count, sums of the numeric fields, and for rasters size and mean. "Same result?" in the report
  says where they differ.
- **Two profiles:** `desktop` (all cores, RustGIS's default threads) and `laptop` (both programs
  pinned to two cores with `taskset`, RustGIS with `--threads 2`, GDAL with `GDAL_NUM_THREADS=2`),
  after the two-core budget in RustGIS#4678.

### Matching the parameters

- **Buffer:** RustGIS draws a point's circle with 128 edges; QGIS's `SEGMENTS` counts per quarter
  circle, so it runs with `SEGMENTS=32`. Both outputs have 129 vertices per circle and the same
  total area. (QGIS's default of 5 would make 21-vertex circles and flatter the comparison.)
- **IDW:** QGIS 4.4's `qgis_process` no longer lists `qgis:idwinterpolation`, so QGIS runs
  `gdal:gridinversedistance` (power 2, no search radius, all points), the same grid as RustGIS.
- **Drawing:** `rustgis-cli render` against QGIS's *Convert map to raster* (`native:rasterize`), both
  drawing every parcel with the default style at 1,600 x 1,600 pixels.
- **Reprojection:** RustGIS reprojects while it writes (`share.exportLayer` with `crs`), QGIS runs
  *Reproject layer* to a file.

## Running it

Linux only (it uses `taskset` and `os.wait4`).

```bash
# 1. QGIS 4.x from conda-forge (the Ubuntu archive only has 3.34)
micromamba create -y -n qgis4 -c conda-forge "qgis=4.4" python=3.13

# 2. A release build of the RustGIS command line
cargo build --release --locked -p rustgis-cli

# 3. The data (about 500 MB, under a minute)
micromamba run -n qgis4 python benchmarks/qgis/scripts/make_data.py /path/to/bench-data

# 4. The benchmark (desktop, then the two-core laptop profile)
python3 benchmarks/qgis/scripts/bench.py --data /path/to/bench-data \
    --rustgis target/release/rustgis-cli --profile desktop
python3 benchmarks/qgis/scripts/bench.py --data /path/to/bench-data \
    --rustgis target/release/rustgis-cli --profile laptop

# 5. The tables (RESULTS.md puts them in context)
cd benchmarks/qgis/scripts && python3 report.py ../results/*/results.json > tables.md
```

`--size quick` runs only the small tasks (a couple of minutes), `--only buffer_100k,dissolve_100k`
picks tasks, `--reps` and `--warmup` change the runs.

To add a test, add a task to `scripts/tasks.py` with the QGIS algorithm and its parameters, the
RustGIS commands, and the file each side writes.

## Limits

- **One machine, one operating system.** Results from a cloud VM vary from run to run; check
  min and max in `results.json`. They don't establish Windows, macOS or laptop performance.
- **Synthetic data.** It is regular, valid and in a projected system. Real data (invalid
  geometries, many fields, lon/lat input, multipart features) can change the picture: the
  3.2 M-building and 450k-parcel tests in RustGIS#4678 complement this one.
- **The command line, not the desktop app.** Neither app's window, drawing on screen or layer
  loading is measured. `render_100k` measures drawing to an image only.
- **Only what both do the same way.** Where the two programs differ in method (contour lines are
  split differently; Union splits overlapping pieces differently; slope differs at the DEM's edge),
  the report says so, and the times compare jobs that are close, not identical.
