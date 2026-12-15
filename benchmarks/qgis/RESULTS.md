# RustGIS x QGIS: results

Measured on 15 December 2026 with the harness in this folder ([README](README.md)): `rustgis-cli`
at commit `3722b91` (release build) against **QGIS 4.4.0** (conda-forge, GDAL 3.13, GEOS 3.15),
on a cloud VM with an Intel Xeon at 2.1 GHz, 4 logical cores and 15 GiB, Ubuntu 24.04. Each
number is the median of 3 runs after a warm-up. The tests are those of the published
QGIS x ArcGIS Pro comparisons, adapted ([where each one comes from](README.md#where-the-tests-come-from)).

## Summary

- **RustGIS is faster on 21 of the 24 tests** on four cores, and 19 on two, against QGIS's
  algorithm time alone (start-up left out). The overlay tools lead by the widest margins:
  Dissolve **13x**, Union **12x**, Intersect **5.7x**, Zonal Statistics **7.7x**, Count Points in
  Polygon **4.2x**. On two cores the margins narrow but hold (Dissolve 11x, Union 9x, Zonal
  Statistics 5x, Intersect 4.7x).
- **Start-up dominates small jobs in QGIS.** A fresh QGIS process spends about 1.1–1.2 s before
  any work; `rustgis-cli` about 0.04 s. Run as commands, RustGIS is 2–34x faster on the jobs
  QGIS finishes in under 3 s, drawing aside (1.0–1.1x).
- **RustGIS uses less memory on 23 of the 24 tests**, 14–74% of QGIS's peak (QGIS's floor is
  about 370–410 MiB). The exception is **Buffer on 1 million points: 2.4 GiB against 450 MiB**,
  because RustGIS holds the whole output before writing it, while QGIS writes as it goes.
- **Where QGIS is ahead:**
  - **Clip of 642k contour lines** (Don Meltz's "clipping contest"): 20.4 s against 5.7 s, with 67 s
    of CPU against 7 s. Cause found and fixed on this branch, see [below](#clip-on-lines-after-the-fix):
    now 7.3 s and 15 s of CPU, still 1.5x QGIS's time.
  - **Drawing 100k parcels to an image:** 1.8 s against 0.65 s (2.8x).
  - **Contour lines from the DEM:** 3.9 s against GDAL's 2.75 s (1.4x).
  - **Slope** ties on four cores (0.71 s against 0.74 s) only by using three times QGIS's CPU;
    on two cores QGIS is slightly ahead (1.05 s against 1.17 s), as it is on Reproject of 100k
    parcels (1.56 s against 1.65 s).
- **Results agree.** Buffer, Convex Hull, Intersect, Dissolve, Reproject, Count Points, Zonal
  Statistics and IDW give the same features, areas and field sums. Union and Clip give the same
  area or length in a different number of features. **Contour lines differ**: RustGIS's are
  3.9% shorter and 23% more numerous than GDAL's at every level, which is worth a look.

## Findings for the RustGIS roadmap

These line up with the open items in
[RustGIS#4678](https://github.com/opengeos/RustGIS/issues/4678) ("close the remaining
performance gaps": over twice the fastest comparable time and over a second lost).

1. **Clip on line layers skipped its fast path** (fixed on this branch). Clip keeps a polygon
   wholly inside a mask, and drops one wholly outside, without the boolean overlay. Lines always
   went through the overlay against the whole mask. Lines of one stretch now take the same path
   when the overlay would give them back unchanged.
2. **Buffer's time is in writing, not buffering.** On 100k points, the buffer itself takes
   0.43 s; writing its 12.9 M vertices to a GeoPackage takes about 4.5 s on one core (about 1.7 s
   to reproject the geodesic buffers' longitude/latitude back to UTM, about 2.8 s to write). On
   1 M points it holds 2.4 GiB. Chunked and parallel writing (#4678) would close this.
3. **Drawing to an image** is 2.8x QGIS's *Convert map to raster* on 100k polygons (1.8 s, of
   which reading the GeoPackage is about 0.5 s).
4. **Contour lines** are 1.4x slower than GDAL's and don't match its lengths (see above).
5. **Slope** uses about three times the CPU of QGIS's native Slope for the same elapsed time on
   four cores.

## Clip on lines after the fix

Same test, same data and output (`results/after-line-clip-*`); only the line fast path added (`crates/analysis/src/tools.rs`,
`line_to_place` and `line_kept_whole`). The output has the same 218,979 features, total length,
vertex count, field sums and extent as before.

| Profile | QGIS algorithm | RustGIS before | RustGIS after | CPU before / after | Peak MiB before / after |
|---|---:|---:|---:|---:|---:|
| Desktop (4 cores) | 4.98–5.69 s | 20.41 s | **7.27 s** (2.8x faster) | 67.3 s / **14.8 s** | 515 / 501 |
| Laptop (2 cores) | 4.94–5.87 s | 35.72 s | **9.13 s** (3.9x faster) | 66.5 s / **13.5 s** | 493 / 485 |

The rest of RustGIS's time is reading the 642k lines (about 4 s) and the lines that do cross
the mask's edge.

## All results

"QGIS command" is `qgis_process`-like: a fresh process, start-up included. "QGIS algorithm" is
`processing.run()` alone inside that process, the fairest comparison. RustGIS's time always
includes its own start-up (about 0.04 s). A speed-up above 1 means RustGIS is faster. CPU time
is user + system, so a CPU time above the elapsed time means several cores were used. Peak
memory is the process's maximum resident set.

The drawing test was rerun after the first run (QGIS had rounded its image up to 2,048 pixels,
and the laptop profile's `--threads` came before the file); RustGIS's drawing code is the same
in both builds.

### Desktop profile: all 4 cores —: Intel(R) Xeon(R) Processor @ 2.10GHz, 4 logical cores, 15 GiB

RustGIS commit `3722b91` (release build); QGIS 4.4.0-Auckland 'Auckland' (exported); median of 3 runs after 1 warm-up; 2026-12-15T03:46:58.

| Test | QGIS command (s) | QGIS algorithm (s) | RustGIS (s) | RustGIS faster than QGIS command | ... than QGIS algorithm | CPU s QGIS / RustGIS | Peak MiB QGIS / RustGIS | Same result? |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| Start-up: copy one polygon (GPKG -> GPKG) | 1.22 | 0.14 | 0.04 | **33.7x** | **3.9x** | 1.56 / 0.03 | 413 / 56 | same |
| Read 10k parcels (GPKG), write FlatGeobuf | 1.30 | 0.22 | 0.10 | **13.6x** | **2.3x** | 1.61 / 0.13 | 416 / 69 | same |
| Read 100k parcels (GPKG), write FlatGeobuf | 2.06 | 0.97 | 0.71 | **2.9x** | **1.4x** | 2.39 / 1.15 | 452 / 182 | same |
| Buffer 10k points by 100 m | 1.88 | 0.77 | 0.55 | **3.4x** | **1.4x** | 2.16 / 0.56 | 417 / 83 | same |
| Buffer 100k points by 100 m | 7.40 | 6.27 | 4.87 | **1.5x** | **1.3x** | 7.59 / 5.13 | 421 / 296 | same |
| Buffer 1m points by 100 m | 67.69 | 66.40 | 60.40 | **1.1x** | **1.1x** | 67.46 / 63.18 | 450 / 2457 | same |
| Convex hull of each of 10k parcels | 1.48 | 0.33 | 0.20 | **7.4x** | **1.7x** | 1.77 / 0.22 | 418 / 72 | same |
| Convex hull of each of 100k parcels | 3.44 | 2.28 | 1.69 | **2.0x** | **1.3x** | 3.63 / 2.16 | 425 / 176 | same |
| Intersect 10k parcels x 5.7k hexagons | 4.32 | 3.21 | 0.61 | **7.1x** | **5.3x** | 4.53 / 1.03 | 424 / 93 | same |
| Intersect 100k parcels x 5.7k hexagons | 19.26 | 18.14 | 3.18 | **6.0x** | **5.7x** | 19.31 / 5.46 | 425 / 254 | same |
| Union 10k parcels x 5.7k hexagons | 9.47 | 8.42 | 0.68 | **14.0x** | **12.5x** | 9.66 / 1.34 | 425 / 94 | same area, 37,134 / 34,106 features |
| Clip 642k contour lines by a 2,000-vertex polygon | 6.81 | 5.69 | 20.41 | 0.33x | 0.28x | 7.09 / 67.34 | 709 / 515 | same length, 218,982 / 218,979 features |
| Dissolve 10k parcels by zone | 2.05 | 0.89 | 0.09 | **22.2x** | **9.6x** | 2.32 / 0.13 | 425 / 68 | same |
| Dissolve 100k parcels by zone | 8.78 | 7.69 | 0.58 | **15.1x** | **13.2x** | 8.92 / 0.96 | 493 / 152 | same |
| Reproject 10k parcels UTM 23S -> WGS 84 | 1.30 | 0.26 | 0.16 | **8.3x** | **1.7x** | 1.64 / 0.23 | 418 / 67 | same |
| Reproject 100k parcels UTM 23S -> WGS 84 | 2.60 | 1.54 | 1.38 | **1.9x** | **1.1x** | 2.93 / 2.20 | 424 / 145 | same |
| Count 100k points in 5.7k hexagons | 1.98 | 0.95 | 0.20 | **9.8x** | **4.7x** | 2.34 / 0.26 | 420 / 76 | same |
| Count 1m points in 5.7k hexagons | 6.02 | 4.95 | 1.18 | **5.1x** | **4.2x** | 6.28 / 1.83 | 420 / 213 | same |
| Slope of a 4000 x 4000 DEM (16 M cells) -> GeoTIFF | 1.77 | 0.74 | 0.71 | **2.5x** | **1.0x** | 2.12 / 2.20 | 456 / 247 | mean 0.03% apart |
| Hillshade of a 4000 x 4000 DEM (16 M cells) -> GeoTIFF | 2.31 | 1.30 | 0.47 | **4.9x** | **2.8x** | 2.67 / 1.39 | 457 / 206 | mean within 0.01% |
| Zonal statistics (count, mean, min, max) of the DEM in 5.7k hexagons | 3.99 | 2.92 | 0.38 | **10.5x** | **7.7x** | 4.32 / 1.00 | 486 / 135 | same |
| IDW (power 2) of 1k points onto a 500 x 500 grid (200 m) | 1.25 | 0.20 | 0.12 | **10.8x** | **1.7x** | 1.64 / 0.25 | 413 / 64 | same |
| Contour lines every 20 m from the 16 M-cell DEM | 3.80 | 2.75 | 3.88 | 0.98x | 0.71x | 4.20 / 4.21 | 409 / 215 | length 3.94% apart; 160,272 / 197,148 features |
| Draw all 100k parcels to a 1600 x 1600 image | 1.95 | 0.65 | 1.81 | **1.1x** | 0.36x | 3.50 / 2.81 | 389 / 207 | same size (pixels not compared) |

### Laptop profile: 2 cores (`taskset`, `--threads 2`) —: Intel(R) Xeon(R) Processor @ 2.10GHz, 4 logical cores, 15 GiB

RustGIS commit `3722b91` (release build); QGIS 4.4.0-Auckland 'Auckland' (exported); median of 3 runs after 1 warm-up; 2026-12-15T04:08:34.

| Test | QGIS command (s) | QGIS algorithm (s) | RustGIS (s) | RustGIS faster than QGIS command | ... than QGIS algorithm | CPU s QGIS / RustGIS | Peak MiB QGIS / RustGIS | Same result? |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| Start-up: copy one polygon (GPKG -> GPKG) | 1.23 | 0.14 | 0.04 | **33.6x** | **3.7x** | 1.32 / 0.03 | 413 / 57 | same |
| Read 10k parcels (GPKG), write FlatGeobuf | 1.32 | 0.21 | 0.11 | **11.6x** | **1.8x** | 1.38 / 0.12 | 416 / 69 | same |
| Read 100k parcels (GPKG), write FlatGeobuf | 1.99 | 0.92 | 0.72 | **2.8x** | **1.3x** | 2.06 / 0.92 | 452 / 182 | same |
| Buffer 10k points by 100 m | 1.84 | 0.77 | 0.51 | **3.6x** | **1.5x** | 1.89 / 0.51 | 417 / 83 | same |
| Buffer 100k points by 100 m | 7.05 | 6.00 | 4.90 | **1.4x** | **1.2x** | 7.09 / 4.93 | 421 / 296 | same |
| Buffer 1m points by 100 m | 65.22 | 64.15 | 59.84 | **1.1x** | **1.1x** | 65.56 / 61.06 | 451 / 2456 | same |
| Convex hull of each of 10k parcels | 1.40 | 0.33 | 0.19 | **7.6x** | **1.8x** | 1.49 / 0.21 | 372 / 69 | same |
| Convex hull of each of 100k parcels | 3.27 | 2.16 | 1.65 | **2.0x** | **1.3x** | 3.29 / 1.92 | 379 / 167 | same |
| Intersect 10k parcels x 5.7k hexagons | 4.41 | 3.27 | 0.73 | **6.0x** | **4.5x** | 4.40 / 1.01 | 373 / 91 | same |
| Intersect 100k parcels x 5.7k hexagons | 19.54 | 18.51 | 3.93 | **5.0x** | **4.7x** | 19.63 / 5.42 | 380 / 240 | same |
| Union 10k parcels x 5.7k hexagons | 9.43 | 8.36 | 0.91 | **10.4x** | **9.2x** | 9.52 / 1.34 | 378 / 91 | same area, 37,134 / 34,106 features |
| Clip 642k contour lines by a 2,000-vertex polygon | 6.96 | 5.87 | 35.72 | 0.19x | 0.16x | 7.05 / 66.46 | 663 / 493 | same length, 218,982 / 218,979 features |
| Dissolve 10k parcels by zone | 1.90 | 0.85 | 0.09 | **20.4x** | **9.1x** | 2.00 / 0.11 | 379 / 65 | same |
| Dissolve 100k parcels by zone | 8.43 | 7.26 | 0.67 | **12.6x** | **10.8x** | 8.47 / 0.87 | 447 / 150 | same |
| Reproject 10k parcels UTM 23S -> WGS 84 | 1.45 | 0.29 | 0.17 | **8.3x** | **1.6x** | 1.50 / 0.21 | 372 / 65 | same |
| Reproject 100k parcels UTM 23S -> WGS 84 | 2.63 | 1.56 | 1.65 | **1.6x** | 0.95x | 2.71 / 2.12 | 378 / 142 | same |
| Count 100k points in 5.7k hexagons | 2.07 | 1.02 | 0.22 | **9.6x** | **4.7x** | 2.16 / 0.25 | 374 / 75 | same |
| Count 1m points in 5.7k hexagons | 5.84 | 4.80 | 1.37 | **4.3x** | **3.5x** | 5.94 / 1.72 | 374 / 210 | same |
| Slope of a 4000 x 4000 DEM (16 M cells) -> GeoTIFF | 2.10 | 1.05 | 1.17 | **1.8x** | 0.89x | 2.32 / 2.12 | 412 / 238 | mean 0.03% apart |
| Hillshade of a 4000 x 4000 DEM (16 M cells) -> GeoTIFF | 2.77 | 1.70 | 0.71 | **3.9x** | **2.4x** | 2.90 / 1.28 | 412 / 197 | mean within 0.01% |
| Zonal statistics (count, mean, min, max) of the DEM in 5.7k hexagons | 4.01 | 2.96 | 0.59 | **6.8x** | **5.0x** | 4.06 / 1.00 | 433 / 131 | same |
| IDW (power 2) of 1k points onto a 500 x 500 grid (200 m) | 1.28 | 0.19 | 0.15 | **8.3x** | **1.2x** | 1.37 / 0.24 | 368 / 64 | same |
| Contour lines every 20 m from the 16 M-cell DEM | 4.23 | 3.15 | 3.89 | **1.1x** | 0.81x | 4.44 / 4.10 | 362 / 211 | length 3.94% apart; 160,272 / 197,148 features |
| Draw all 100k parcels to a 1600 x 1600 image | 2.10 | 0.89 | 2.03 | **1.0x** | 0.44x | 2.77 / 2.55 | 385 / 207 | same size (pixels not compared) |

## Caveats

- One cloud VM, one run of each profile: the min and max of each test's three runs are in
  `results/*/results.json`. A desktop or laptop will give other numbers.
- Synthetic, clean data in a projected system; real data (invalid geometries, wide tables,
  longitude/latitude input) can change the picture. The 3.2-million-building and
  450k-parcel tests in RustGIS#4678 complement these.
- The command line only. The desktop app's window, layer loading and on-screen drawing are not
  measured.
- Where the two programs differ in method (Union's and Clip's split into features, contour
  tracing, slope at the DEM's edge) the times compare close jobs, not identical ones.
