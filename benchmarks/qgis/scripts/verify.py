"""Summarise a benchmark output so QGIS's and RustGIS's results can be compared.

Usage: python verify.py <file> [<file> ...]  ->  one JSON object per file on stdout.
Vector: feature count, total area (polygons), total length (lines), vertex count, bounds.
Raster: size, valid cells, mean, min, max. Image: size only.
Needs the GDAL/OGR Python bindings (the QGIS conda environment has them).
"""
import json
import os
import sys

from osgeo import gdal, ogr

gdal.UseExceptions()
ogr.UseExceptions()


def vector(path):
    ds = ogr.Open(path)
    lyr = ds.GetLayer(0)
    n = 0
    area = 0.0
    length = 0.0
    verts = 0
    for f in lyr:
        n += 1
        g = f.GetGeometryRef()
        if g is None:
            continue
        t = ogr.GT_Flatten(g.GetGeometryType())
        if t in (ogr.wkbPolygon, ogr.wkbMultiPolygon):
            area += g.GetArea()
        elif t in (ogr.wkbLineString, ogr.wkbMultiLineString):
            length += g.Length()
        verts += _count(g)
    # Sums of the numeric fields, so attribute results (counts, zonal means) can be compared too.
    sums = {}
    defn = lyr.GetLayerDefn()
    num = [defn.GetFieldDefn(i).GetName() for i in range(defn.GetFieldCount())
           if defn.GetFieldDefn(i).GetType() in (ogr.OFTInteger, ogr.OFTInteger64, ogr.OFTReal)]
    if num:
        lyr.ResetReading()
        for f in lyr:
            for k in num:
                v = f.GetField(k)
                if v is not None:
                    sums[k] = sums.get(k, 0.0) + v
    ext = lyr.GetExtent()
    srs = lyr.GetSpatialRef()
    return {"features": n, "area": round(area, 3), "length": round(length, 3), "vertices": verts, "field_sums": {k: round(v, 3) for k, v in sums.items()},
            "extent": [round(v, 6) for v in ext],
            "crs": srs.GetAuthorityCode(None) if srs is not None else None}


def _count(g):
    c = g.GetGeometryCount()
    if c == 0:
        return g.GetPointCount()
    return sum(_count(g.GetGeometryRef(i)) for i in range(c))


def raster(path):
    ds = gdal.Open(path)
    b = ds.GetRasterBand(1)
    arr = b.ReadAsArray().astype("float64")
    nd = b.GetNoDataValue()
    import numpy as np
    mask = np.isfinite(arr)
    if nd is not None:
        mask &= arr != nd
    v = arr[mask]
    out = {"width": ds.RasterXSize, "height": ds.RasterYSize, "bands": ds.RasterCount,
           "type": gdal.GetDataTypeName(b.DataType), "valid": int(v.size)}
    if v.size:
        out.update(mean=round(float(v.mean()), 4), min=round(float(v.min()), 4), max=round(float(v.max()), 4))
    return out


def main():
    res = {}
    for p in sys.argv[1:]:
        if not os.path.exists(p):
            res[p] = {"missing": True}
            continue
        try:
            ext = os.path.splitext(p)[1].lower()
            if ext in (".gpkg", ".fgb", ".geojson", ".shp", ".parquet"):
                res[p] = vector(p)
            elif ext == ".png":
                ds = gdal.Open(p)
                res[p] = {"width": ds.RasterXSize, "height": ds.RasterYSize, "bands": ds.RasterCount}
            else:
                res[p] = raster(p)
            res[p]["bytes"] = os.path.getsize(p)
        except Exception as e:  # noqa: BLE001 - report, don't stop the run
            res[p] = {"error": str(e)}
    json.dump(res, sys.stdout)


if __name__ == "__main__":
    main()
