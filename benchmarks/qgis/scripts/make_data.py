"""Generate the synthetic, reproducible test data for the RustGIS x QGIS benchmark.

Everything is seeded, so two machines produce byte-identical inputs. All layers are in
SIRGAS 2000 / UTM zone 23S (EPSG:31983) over a 100 km x 100 km square.

Usage:  python make_data.py <out_dir> [--scale small|full]
Needs numpy and the GDAL/OGR Python bindings (the QGIS conda environment has both).
"""
import argparse
import math
import os
import subprocess
import sys

import numpy as np
from osgeo import gdal, ogr, osr

gdal.UseExceptions()
ogr.UseExceptions()

EPSG = 31983
X0, Y0 = 700_000.0, 7_680_000.0   # lower-left corner
SIZE = 100_000.0                  # 100 km square
SEED = 20261215


def srs():
    s = osr.SpatialReference()
    s.ImportFromEPSG(EPSG)
    return s


def new_layer(path, name, gtype, fields):
    if os.path.exists(path):
        os.remove(path)
    ds = ogr.GetDriverByName("GPKG").CreateDataSource(path)
    lyr = ds.CreateLayer(name, srs(), gtype, options=["SPATIAL_INDEX=YES"])
    for fname, ftype in fields:
        lyr.CreateField(ogr.FieldDefn(fname, ftype))
    return ds, lyr


def terrain(x, y):
    """A smooth, deterministic 'mountainous' surface in metres (600-1300 m)."""
    u = (x - X0) / SIZE
    v = (y - Y0) / SIZE
    z = 900.0
    rng = np.random.default_rng(SEED)
    for _ in range(24):
        fx, fy = rng.uniform(1, 14, 2)
        ph = rng.uniform(0, 2 * math.pi, 2)
        amp = rng.uniform(8, 60) / math.sqrt(fx * fy)
        z = z + amp * 6 * np.sin(2 * math.pi * fx * u + ph[0]) * np.cos(2 * math.pi * fy * v + ph[1])
    for _ in range(12):
        cx, cy = rng.uniform(0, 1, 2)
        r = rng.uniform(0.03, 0.15)
        h = rng.uniform(-150, 250)
        z = z + h * np.exp(-((u - cx) ** 2 + (v - cy) ** 2) / (2 * r * r))
    return z


def make_dem(out, cells):
    path = os.path.join(out, "dem.tif")
    res = SIZE / cells
    xs = X0 + (np.arange(cells) + 0.5) * res
    drv = gdal.GetDriverByName("GTiff")
    ds = drv.Create(path, cells, cells, 1, gdal.GDT_Float32,
                    options=["TILED=YES", "COMPRESS=DEFLATE", "PREDICTOR=3", "BIGTIFF=IF_SAFER"])
    ds.SetGeoTransform((X0, res, 0, Y0 + SIZE, 0, -res))
    ds.SetProjection(srs().ExportToWkt())
    band = ds.GetRasterBand(1)
    band.SetNoDataValue(-9999)
    rng = np.random.default_rng(SEED + 1)
    step = 512
    for r0 in range(0, cells, step):
        rows = min(step, cells - r0)
        ys = Y0 + SIZE - (np.arange(r0, r0 + rows) + 0.5) * res
        gx, gy = np.meshgrid(xs, ys)
        z = terrain(gx, gy) + rng.normal(0, 1.5, gx.shape)
        band.WriteArray(z.astype(np.float32), 0, r0)
    band.ComputeStatistics(False)
    ds = None
    print("dem.tif", cells, "x", cells, f"@ {res:g} m")


def make_points(out, n, tag):
    rng = np.random.default_rng(SEED + n)
    xs = rng.uniform(X0, X0 + SIZE, n)
    ys = rng.uniform(Y0, Y0 + SIZE, n)
    val = terrain(xs, ys) + rng.normal(0, 5, n)
    cls = rng.integers(0, 10, n)
    path = os.path.join(out, f"points_{tag}.gpkg")
    ds, lyr = new_layer(path, f"points_{tag}", ogr.wkbPoint,
                        [("id", ogr.OFTInteger), ("value", ogr.OFTReal), ("cls", ogr.OFTInteger)])
    defn = lyr.GetLayerDefn()
    lyr.StartTransaction()
    for i in range(n):
        f = ogr.Feature(defn)
        f.SetField(0, i)
        f.SetField(1, float(val[i]))
        f.SetField(2, int(cls[i]))
        g = ogr.Geometry(ogr.wkbPoint)
        g.AddPoint_2D(float(xs[i]), float(ys[i]))
        f.SetGeometryDirectly(g)
        lyr.CreateFeature(f)
    lyr.CommitTransaction()
    ds = None
    print(os.path.basename(path), n)


def make_parcels(out, n_side, tag, block=20, k=3):
    """A jittered grid of n_side x n_side parcels with shared, wiggly edges (topologically clean).

    Each edge gets k intermediate vertices offset by a deterministic amount, so neighbours share
    the exact same boundary. 'zone' groups block x block parcels (for Dissolve).
    """
    rng = np.random.default_rng(SEED + n_side)
    cell = SIZE / n_side
    jit = 0.25 * cell
    nx = n_side + 1
    gx = X0 + np.arange(nx) * cell
    gy = Y0 + np.arange(nx) * cell
    NX, NY = np.meshgrid(gx, gy, indexing="ij")
    J = rng.uniform(-jit, jit, (nx, nx, 2))
    J[0, :, 0] = J[-1, :, 0] = 0
    J[:, 0, 1] = J[:, -1, 1] = 0
    PX, PY = NX + J[..., 0], NY + J[..., 1]
    # Wiggle for horizontal edges (between (i,j) and (i+1,j)) and vertical ones.
    wig = 0.08 * cell
    WH = rng.uniform(-wig, wig, (nx - 1, nx, k))
    WV = rng.uniform(-wig, wig, (nx, nx - 1, k))
    WH[:, 0, :] = WH[:, -1, :] = 0
    WV[0, :, :] = WV[-1, :, :] = 0
    t = np.arange(1, k + 1) / (k + 1)

    def edge(a, b, w, normal):
        (ax, ay), (bx, by) = a, b
        pts = []
        for ti, wi in zip(t, w):
            pts.append((ax + (bx - ax) * ti + normal[0] * wi, ay + (by - ay) * ti + normal[1] * wi))
        return pts

    path = os.path.join(out, f"parcels_{tag}.gpkg")
    ds, lyr = new_layer(path, f"parcels_{tag}", ogr.wkbPolygon,
                        [("id", ogr.OFTInteger), ("zone", ogr.OFTInteger), ("landuse", ogr.OFTInteger),
                         ("owner", ogr.OFTString)])
    defn = lyr.GetLayerDefn()
    landuse = rng.integers(0, 6, (n_side, n_side))
    lyr.StartTransaction()
    fid = 0
    zones_per_row = math.ceil(n_side / block)
    for i in range(n_side):
        for j in range(n_side):
            p00 = (PX[i, j], PY[i, j]); p10 = (PX[i + 1, j], PY[i + 1, j])
            p11 = (PX[i + 1, j + 1], PY[i + 1, j + 1]); p01 = (PX[i, j + 1], PY[i, j + 1])
            ring = [p00] + edge(p00, p10, WH[i, j], (0, 1)) + [p10]
            ring += edge(p10, p11, WV[i + 1, j], (1, 0)) + [p11]
            ring += edge(p11, p01, WH[i, j + 1][::-1], (0, 1)) + [p01]
            ring += edge(p01, p00, WV[i, j][::-1], (1, 0)) + [p00]
            r = ogr.Geometry(ogr.wkbLinearRing)
            for x, y in ring:
                r.AddPoint_2D(float(x), float(y))
            g = ogr.Geometry(ogr.wkbPolygon)
            g.AddGeometryDirectly(r)
            f = ogr.Feature(defn)
            f.SetField(0, fid)
            f.SetField(1, int((i // block) * zones_per_row + (j // block)))
            f.SetField(2, int(landuse[i, j]))
            f.SetField(3, f"owner {fid % 997}")
            f.SetGeometryDirectly(g)
            lyr.CreateFeature(f)
            fid += 1
    lyr.CommitTransaction()
    ds = None
    print(os.path.basename(path), fid)


def make_hexes(out, radius, tag):
    """Flat-topped hexagons covering the square (zones for zonal statistics and overlay)."""
    path = os.path.join(out, f"hex_{tag}.gpkg")
    ds, lyr = new_layer(path, f"hex_{tag}", ogr.wkbPolygon, [("hex_id", ogr.OFTInteger), ("region", ogr.OFTInteger)])
    defn = lyr.GetLayerDefn()
    w = 1.5 * radius
    h = math.sqrt(3) * radius
    lyr.StartTransaction()
    fid = 0
    col = 0
    x = X0 + radius * 0.5
    while x - radius < X0 + SIZE:
        y = Y0 + (h / 2 if col % 2 else 0)
        while y - h / 2 < Y0 + SIZE:
            r = ogr.Geometry(ogr.wkbLinearRing)
            for a in range(7):
                ang = math.radians(60 * (a % 6))
                r.AddPoint_2D(x + radius * math.cos(ang), y + radius * math.sin(ang))
            g = ogr.Geometry(ogr.wkbPolygon)
            g.AddGeometryDirectly(r)
            f = ogr.Feature(defn)
            f.SetField(0, fid)
            f.SetField(1, (col // 8) * 100 + int((y - Y0) // (8 * h)))
            f.SetGeometryDirectly(g)
            lyr.CreateFeature(f)
            fid += 1
            y += h
        x += w
        col += 1
    lyr.CommitTransaction()
    ds = None
    print(os.path.basename(path), fid)


def make_clip_area(out):
    """One irregular 'municipality' polygon (2,000 vertices) over the middle of the square."""
    rng = np.random.default_rng(SEED + 7)
    cx, cy = X0 + SIZE / 2, Y0 + SIZE / 2
    n = 2000
    ang = np.linspace(0, 2 * math.pi, n, endpoint=False)
    rad = 0.33 * SIZE * np.ones(n)
    for kk in range(1, 40):
        rad += 0.25 * SIZE / (kk ** 1.3) * 0.15 * np.sin(kk * ang + rng.uniform(0, 2 * math.pi))
    path = os.path.join(out, "clip_area.gpkg")
    ds, lyr = new_layer(path, "clip_area", ogr.wkbPolygon, [("name", ogr.OFTString)])
    r = ogr.Geometry(ogr.wkbLinearRing)
    for a, rr in zip(ang, rad):
        r.AddPoint_2D(float(cx + rr * math.cos(a)), float(cy + rr * math.sin(a)))
    r.CloseRings()
    g = ogr.Geometry(ogr.wkbPolygon)
    g.AddGeometryDirectly(r)
    f = ogr.Feature(lyr.GetLayerDefn())
    f.SetField(0, "Municipio Teste")
    f.SetGeometryDirectly(g)
    lyr.CreateFeature(f)
    ds = None
    print("clip_area.gpkg 1")


def make_contours(out, interval):
    """Contour lines from the DEM, as in Don Meltz's 'clipping contest' (clip contours by a polygon)."""
    dem = os.path.join(out, "dem.tif")
    path = os.path.join(out, "contours.gpkg")
    if os.path.exists(path):
        os.remove(path)
    src = gdal.Open(dem)
    ds = ogr.GetDriverByName("GPKG").CreateDataSource(path)
    lyr = ds.CreateLayer("contours", srs(), ogr.wkbLineString)
    lyr.CreateField(ogr.FieldDefn("id", ogr.OFTInteger))
    lyr.CreateField(ogr.FieldDefn("elev", ogr.OFTReal))
    lyr.StartTransaction()
    gdal.ContourGenerate(src.GetRasterBand(1), interval, 0, [], 1, -9999, lyr, 0, 1)
    lyr.CommitTransaction()
    n = lyr.GetFeatureCount()
    ds = None
    print("contours.gpkg", n)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--scale", choices=["small", "full"], default="full")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    full = a.scale == "full"
    make_dem(a.out, 4000 if full else 1000)            # 16 M cells @ 25 m (full)
    for n, tag in [(1_000, "1k"), (10_000, "10k"), (100_000, "100k")] + ([(1_000_000, "1m")] if full else []):
        make_points(a.out, n, tag)
    make_parcels(a.out, 100, "10k")                    # 10,000 parcels, 1 km
    if full:
        make_parcels(a.out, 316, "100k")               # 99,856 parcels, ~316 m
    make_hexes(a.out, 830.0, "5k")                     # ~5,600 hexagons (geobenchmark zonal stats: 5,000)
    make_clip_area(a.out)
    make_contours(a.out, 5.0 if full else 20.0)


if __name__ == "__main__":
    sys.exit(main())
