"""The benchmark tasks: the same job written once for QGIS (qgis_process) and once for RustGIS
(rustgis-cli), with where each test comes from in the QGIS x ArcGIS Pro literature.

Every task reads its inputs from files and writes its result to a file on both sides, so the
times include reading and writing, as in the published QGIS x ArcGIS comparisons.
"""
import json

# Where each test comes from. Kept short; the README has the full references.
REFS = {
    "debicka": "Dębicka & Szombara 2018, ArcGIS 10.5 x QGIS 2.18 runtime (buffer, convex hull, intersection)",
    "meltz": "Don Meltz 2012, ArcGIS x QGIS 'clipping contest' (contours clipped by a polygon)",
    "gisgeo": "GIS Geography, ArcGIS Pro x QGIS 3 speed test (buffer of 16k points, IDW)",
    "xyht": "xyHt 2015, 'QGIS v ArcGIS: the rematch' (load and export times)",
    "esri": "Esri Pairwise Dissolve / pairwise overlay benchmarks (ArcGIS Pro)",
    "cartolab": "Cartolab desktop GIS comparison (buffer, clip, union, intersect, reproject)",
    "geobench": "geofileops/geobenchmark (vector IO, zonal statistics over 5,000 polygons)",
    "geoawesome": "Geoawesome 2026, RustGIS 0.4 x QGIS 3.34 (start-up, buffer 100k, slope, IDW, drawing) - RustGIS#1227",
    "rustgis": "RustGIS#1111 / #4678 tracking issues (hillshade, Summarize Within, drawing all polygons)",
}


def _cmd(cid, params=None):
    return f"{cid}={json.dumps(params)}" if params is not None else cid


def _gp(tool, params):
    return _cmd("gp.run", {"tool": tool, "params": params})


def _export(layer, path, **kw):
    return _cmd("share.exportLayer", {"layer": layer, "path": path, **kw})


def _export_raster(layer, path):
    return _cmd("share.exportRaster", {"layer": layer, "path": path})


def tasks(D, O):
    """D: data folder, O: output folder. Returns the list of task dicts.

    Each task: id, title, ref, kind (vector|raster|image|none), size (quick|full),
    qgis: [algorithm, {PARAM: value}], rgis: {"data": [...], "cmds": [...]} or {"argv": [...]},
    out_q / out_r: the files each side writes.
    """
    T = []

    def add(**t):
        T.append(t)

    # --- 0. Start-up: the smallest job, read one polygon and write it -------------------------
    add(id="startup", title="Start-up: copy one polygon (GPKG -> GPKG)", ref=["geoawesome", "xyht"],
        kind="vector", size="quick",
        qgis=["native:savefeatures", {"INPUT": f"{D}/clip_area.gpkg", "OUTPUT": f"{O}/q_startup.gpkg"}],
        rgis={"data": [f"{D}/clip_area.gpkg"], "cmds": [_export("clip_area", f"{O}/r_startup.gpkg")]},
        out_q=f"{O}/q_startup.gpkg", out_r=f"{O}/r_startup.gpkg")

    # --- 1. I/O: read 100k parcels, write FlatGeobuf ------------------------------------------
    for tag, size in (("10k", "quick"), ("100k", "full")):
        add(id=f"io_fgb_{tag}", title=f"Read {tag} parcels (GPKG), write FlatGeobuf", ref=["geobench", "xyht"],
            kind="vector", size=size,
            qgis=["native:savefeatures", {"INPUT": f"{D}/parcels_{tag}.gpkg", "OUTPUT": f"{O}/q_io_{tag}.fgb"}],
            rgis={"data": [f"{D}/parcels_{tag}.gpkg"], "cmds": [_export(f"parcels_{tag}", f"{O}/r_io_{tag}.fgb")]},
            out_q=f"{O}/q_io_{tag}.fgb", out_r=f"{O}/r_io_{tag}.fgb")

    # --- 2. Buffer points, 100 m, 128 edges per circle on both sides --------------------------
    # RustGIS draws a point's circle with 128 edges; QGIS's SEGMENTS is per quarter circle, so 32.
    for tag, size in (("10k", "quick"), ("100k", "quick"), ("1m", "full")):
        add(id=f"buffer_{tag}", title=f"Buffer {tag} points by 100 m", ref=["gisgeo", "debicka", "geoawesome"],
            kind="vector", size=size,
            qgis=["native:buffer", {"INPUT": f"{D}/points_{tag}.gpkg", "DISTANCE": 100, "SEGMENTS": 32,
                                    "OUTPUT": f"{O}/q_buffer_{tag}.gpkg"}],
            rgis={"data": [f"{D}/points_{tag}.gpkg"],
                  "cmds": [_gp("buffer", {"input": f"points_{tag}", "distance": 100, "units": "Meters", "output": "buf"}),
                           _export("buf", f"{O}/r_buffer_{tag}.gpkg")]},
            out_q=f"{O}/q_buffer_{tag}.gpkg", out_r=f"{O}/r_buffer_{tag}.gpkg")

    # --- 3. Convex hull of each parcel ---------------------------------------------------------
    for tag, size in (("10k", "quick"), ("100k", "full")):
        add(id=f"convexhull_{tag}", title=f"Convex hull of each of {tag} parcels", ref=["debicka"],
            kind="vector", size=size,
            qgis=["native:convexhull", {"INPUT": f"{D}/parcels_{tag}.gpkg", "OUTPUT": f"{O}/q_hull_{tag}.gpkg"}],
            rgis={"data": [f"{D}/parcels_{tag}.gpkg"],
                  "cmds": [_gp("convexHull", {"input": f"parcels_{tag}", "group": "None", "output": "hull"}),
                           _export("hull", f"{O}/r_hull_{tag}.gpkg")]},
            out_q=f"{O}/q_hull_{tag}.gpkg", out_r=f"{O}/r_hull_{tag}.gpkg")

    # --- 4. Intersect parcels with hexagons ----------------------------------------------------
    for tag, size in (("10k", "quick"), ("100k", "full")):
        add(id=f"intersect_{tag}", title=f"Intersect {tag} parcels x 5.7k hexagons", ref=["debicka", "cartolab", "rustgis"],
            kind="vector", size=size,
            qgis=["native:intersection", {"INPUT": f"{D}/parcels_{tag}.gpkg", "OVERLAY": f"{D}/hex_5k.gpkg",
                                          "OUTPUT": f"{O}/q_intersect_{tag}.gpkg"}],
            rgis={"data": [f"{D}/parcels_{tag}.gpkg", f"{D}/hex_5k.gpkg"],
                  "cmds": [_gp("intersect", {"input": f"parcels_{tag}", "overlay": "hex_5k", "output": "isect"}),
                           _export("isect", f"{O}/r_intersect_{tag}.gpkg")]},
            out_q=f"{O}/q_intersect_{tag}.gpkg", out_r=f"{O}/r_intersect_{tag}.gpkg")

    # --- 5. Union ------------------------------------------------------------------------------
    add(id="union_10k", title="Union 10k parcels x 5.7k hexagons", ref=["cartolab"],
        kind="vector", size="quick",
        qgis=["native:union", {"INPUT": f"{D}/parcels_10k.gpkg", "OVERLAY": f"{D}/hex_5k.gpkg",
                               "OUTPUT": f"{O}/q_union_10k.gpkg"}],
        rgis={"data": [f"{D}/parcels_10k.gpkg", f"{D}/hex_5k.gpkg"],
              "cmds": [_gp("union", {"input": "parcels_10k", "overlay": "hex_5k", "output": "uni"}),
                       _export("uni", f"{O}/r_union_10k.gpkg")]},
        out_q=f"{O}/q_union_10k.gpkg", out_r=f"{O}/r_union_10k.gpkg")

    # --- 6. Clip contours by a municipality (Meltz's clipping contest) -------------------------
    add(id="clip_contours", title="Clip 642k contour lines by a 2,000-vertex polygon", ref=["meltz", "cartolab"],
        kind="vector", size="full",
        qgis=["native:clip", {"INPUT": f"{D}/contours.gpkg", "OVERLAY": f"{D}/clip_area.gpkg",
                              "OUTPUT": f"{O}/q_clip.gpkg"}],
        rgis={"data": [f"{D}/contours.gpkg", f"{D}/clip_area.gpkg"],
              "cmds": [_gp("clip", {"input": "contours", "clip": "clip_area", "output": "clipped"}),
                       _export("clipped", f"{O}/r_clip.gpkg")]},
        out_q=f"{O}/q_clip.gpkg", out_r=f"{O}/r_clip.gpkg")

    # --- 7. Dissolve parcels by zone -----------------------------------------------------------
    for tag, size in (("10k", "quick"), ("100k", "full")):
        add(id=f"dissolve_{tag}", title=f"Dissolve {tag} parcels by zone", ref=["esri", "cartolab"],
            kind="vector", size=size,
            qgis=["native:dissolve", {"INPUT": f"{D}/parcels_{tag}.gpkg", "FIELD": "zone",
                                      "OUTPUT": f"{O}/q_dissolve_{tag}.gpkg"}],
            rgis={"data": [f"{D}/parcels_{tag}.gpkg"],
                  "cmds": [_gp("dissolve", {"input": f"parcels_{tag}", "field": "zone", "output": "diss"}),
                           _export("diss", f"{O}/r_dissolve_{tag}.gpkg")]},
            out_q=f"{O}/q_dissolve_{tag}.gpkg", out_r=f"{O}/r_dissolve_{tag}.gpkg")

    # --- 8. Reproject parcels to WGS 84 --------------------------------------------------------
    for tag, size in (("10k", "quick"), ("100k", "full")):
        add(id=f"reproject_{tag}", title=f"Reproject {tag} parcels UTM 23S -> WGS 84", ref=["cartolab"],
            kind="vector", size=size,
            qgis=["native:reprojectlayer", {"INPUT": f"{D}/parcels_{tag}.gpkg", "TARGET_CRS": "EPSG:4326",
                                            "OUTPUT": f"{O}/q_reproject_{tag}.gpkg"}],
            rgis={"data": [f"{D}/parcels_{tag}.gpkg"],
                  "cmds": [_export(f"parcels_{tag}", f"{O}/r_reproject_{tag}.gpkg", crs="EPSG:4326")]},
            out_q=f"{O}/q_reproject_{tag}.gpkg", out_r=f"{O}/r_reproject_{tag}.gpkg")

    # --- 9. Count points in polygons -----------------------------------------------------------
    for tag, size in (("100k", "quick"), ("1m", "full")):
        add(id=f"countpoints_{tag}", title=f"Count {tag} points in 5.7k hexagons", ref=["rustgis"],
            kind="vector", size=size,
            qgis=["native:countpointsinpolygon", {"POLYGONS": f"{D}/hex_5k.gpkg", "POINTS": f"{D}/points_{tag}.gpkg",
                                                  "FIELD": "NUMPOINTS", "OUTPUT": f"{O}/q_count_{tag}.gpkg"}],
            rgis={"data": [f"{D}/hex_5k.gpkg", f"{D}/points_{tag}.gpkg"],
                  "cmds": [_gp("countPoints", {"polygons": "hex_5k", "points": f"points_{tag}", "keepAll": True,
                                               "output": "cnt"}),
                           _export("cnt", f"{O}/r_count_{tag}.gpkg")]},
            out_q=f"{O}/q_count_{tag}.gpkg", out_r=f"{O}/r_count_{tag}.gpkg")

    # --- 10. Slope and hillshade of a 16-million-cell DEM -------------------------------------
    for fn, alg, extra in (("slope", "native:slope", {}),
                           ("hillshade", "native:hillshade", {"AZIMUTH": 315, "V_ANGLE": 45})):
        add(id=f"{fn}_dem", title=f"{fn.capitalize()} of a 4000 x 4000 DEM (16 M cells) -> GeoTIFF",
            ref=["geoawesome", "rustgis"], kind="raster", size="quick",
            qgis=[alg, {"INPUT": f"{D}/dem.tif", "Z_FACTOR": 1, **extra, "OUTPUT": f"{O}/q_{fn}.tif"}],
            rgis={"data": [f"{D}/dem.tif"],
                  "cmds": [_cmd("raster.function", {"layer": "dem", "function": fn, "name": fn}),
                           _export_raster(fn, f"{O}/r_{fn}.tif")]},
            out_q=f"{O}/q_{fn}.tif", out_r=f"{O}/r_{fn}.tif")

    # --- 11. Zonal statistics: 5.7k hexagons over the DEM -------------------------------------
    add(id="zonal_stats", title="Zonal statistics (count, mean, min, max) of the DEM in 5.7k hexagons",
        ref=["geobench"], kind="vector", size="quick",
        qgis=["native:zonalstatisticsfb", {"INPUT": f"{D}/hex_5k.gpkg", "INPUT_RASTER": f"{D}/dem.tif",
                                           "RASTER_BAND": 1, "COLUMN_PREFIX": "z_", "STATISTICS": "0,2,5,6",
                                           "OUTPUT": f"{O}/q_zonal.gpkg"}],
        rgis={"data": [f"{D}/dem.tif", f"{D}/hex_5k.gpkg"],
              "cmds": [_gp("zonalStats", {"raster": "dem", "polygons": "hex_5k", "stats": "Count,Mean,Min,Max",
                                          "prefix": "z_", "output": "zonal"}),
                       _export("zonal", f"{O}/r_zonal.gpkg")]},
        out_q=f"{O}/q_zonal.gpkg", out_r=f"{O}/r_zonal.gpkg")

    # --- 12. IDW interpolation: 1,000 points onto a 500 x 500 grid ----------------------------
    ext = "700000,7680000,800000,7780000"
    add(id="idw_1k", title="IDW (power 2) of 1k points onto a 500 x 500 grid (200 m)", ref=["gisgeo", "geoawesome"],
        kind="raster", size="quick",
        qgis=["gdal:gridinversedistance", {"INPUT": f"{D}/points_1k.gpkg", "Z_FIELD": "value", "POWER": 2,
                                           "SMOOTHING": 0, "RADIUS_1": 0, "RADIUS_2": 0, "MAX_POINTS": 0,
                                           "MIN_POINTS": 0, "NODATA": -9999, "DATA_TYPE": 5,
                                           "EXTRA": f"-txe 700000 800000 -tye 7780000 7680000 -outsize 500 500",
                                           "OUTPUT": f"{O}/q_idw.tif"}],
        rgis={"data": [f"{D}/points_1k.gpkg"],
              "cmds": [_gp("idwInterpolation", {"input": "points_1k", "field": "value", "power": 2, "extent": ext,
                                                "pixelSize": 200, "output": "idw"}),
                       _export_raster("idw", f"{O}/r_idw.tif")]},
        out_q=f"{O}/q_idw.tif", out_r=f"{O}/r_idw.tif")

    # --- 13. Contour lines from the DEM -------------------------------------------------------
    add(id="contour_dem", title="Contour lines every 20 m from the 16 M-cell DEM", ref=["meltz"],
        kind="vector", size="quick",
        qgis=["gdal:contour", {"INPUT": f"{D}/dem.tif", "BAND": 1, "INTERVAL": 20, "FIELD_NAME": "elev",
                               "OUTPUT": f"{O}/q_contour.gpkg"}],
        rgis={"data": [f"{D}/dem.tif"],
              "cmds": [_gp("contour", {"input": "dem", "interval": 20, "output": "cont"}),
                       _export("cont", f"{O}/r_contour.gpkg")]},
        out_q=f"{O}/q_contour.gpkg", out_r=f"{O}/r_contour.gpkg")

    # --- 14. Draw all 100k parcels to an image (map export) -----------------------------------
    # QGIS: "Convert map to raster" draws the layer with its default style, 1600 px across.
    add(id="render_100k", title="Draw all 100k parcels to a 1600 x 1600 image", ref=["xyht", "geoawesome", "rustgis"],
        kind="image", size="full",
        qgis=["native:rasterize", {"LAYERS": f"{D}/parcels_100k.gpkg", "EXTENT": "700000,800000,7680000,7780000 [EPSG:31983]",
                                   "MAP_UNITS_PER_PIXEL": 62.5, "TILE_SIZE": 800, "MAKE_BACKGROUND_TRANSPARENT": False,
                                   "OUTPUT": f"{O}/q_render.tif"}],
        rgis={"argv": ["render", f"{D}/parcels_100k.gpkg", f"{O}/r_render.png", "--width", "1600", "--height", "1600"]},
        out_q=f"{O}/q_render.tif", out_r=f"{O}/r_render.png")

    return T
