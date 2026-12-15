#!/usr/bin/env python3
"""Turn one or more results.json files from bench.py into a Markdown report.

Usage: python3 report.py results/<label>/results.json [more.json ...] > REPORT.md
"""
import json
import sys

import tasks as taskdefs


def rel(a, b):
    if a is None or b is None:
        return None
    if a == b:
        return 0.0
    return abs(a - b) / max(abs(a), abs(b), 1e-12)


def parity(check):
    """A short verdict on whether both programs produced the same result."""
    q, r = (check or {}).get("qgis") or {}, (check or {}).get("rgis") or {}
    if not q or not r or q.get("missing") or r.get("missing") or "error" in q or "error" in r:
        return "not compared"
    notes = []
    if "features" in q:
        same_geom = True
        for k, label in (("area", "area"), ("length", "length")):
            d = rel(q.get(k), r.get(k))
            if q.get(k) and d is not None and d > 1e-6:
                notes.append(f"{label} {d * 100:.2f}% apart")
                same_geom = False
        if q["features"] != r["features"]:
            what = "area" if q.get("area") else "length"
            lead = f"same {what}, " if same_geom else ""
            notes.append(f"{lead}{q['features']:,} / {r['features']:,} features")
        else:
            # Numeric fields both outputs have under the same name (case aside) should add up the same.
            qs = {k.lower(): v for k, v in (q.get("field_sums") or {}).items()}
            rs = {k.lower(): v for k, v in (r.get("field_sums") or {}).items()}
            bad = [k for k in qs.keys() & rs.keys() if rel(qs[k], rs[k]) > 1e-6]
            if bad:
                notes.append("fields differ: " + ", ".join(sorted(bad)))
    elif "valid" not in r or "valid" not in q:
        same = (q.get("width"), q.get("height")) == (r.get("width"), r.get("height"))
        return "same size (pixels not compared)" if same else f"size {q.get('width')}x{q.get('height')} / {r.get('width')}x{r.get('height')}"
    elif "valid" in q:
        if (q.get("width"), q.get("height")) != (r.get("width"), r.get("height")):
            notes.append(f"size {q.get('width')}x{q.get('height')} / {r.get('width')}x{r.get('height')}")
        d = rel(q.get("mean"), r.get("mean"))
        if d is not None and d > 1e-4:
            notes.append(f"mean {d * 100:.2f}% apart")
        elif d is not None and d > 0:
            notes.append(f"mean within {max(d * 100, 0.01):.2f}%")
    else:
        return "image (not compared)"
    return "same" if not notes else "; ".join(notes)


def fmt_s(v):
    if v is None:
        return "-"
    return f"{v:.2f}" if v < 100 else f"{v:.0f}"


def ratio(a, b):
    if not a or not b:
        return "-"
    x = a / b
    return f"**{x:.1f}x**" if x >= 1 else f"{x:.2f}x"


def table(data):
    meta = data["meta"]
    m = meta["machine"]
    out = []
    out.append(f"### Profile `{meta['profile']}`: {m['cpu']}, {m['cores']} logical cores, "
               f"{m['mem_mib'] // 1024} GiB")
    out.append("")
    out.append(f"RustGIS commit `{meta['rustgis_commit']}` (release build); {meta['qgis_version']}; "
               f"median of {meta['reps']} runs after {meta['warmup']} warm-up; {meta['date']}.")
    out.append("")
    out.append("| Test | QGIS command (s) | QGIS algorithm (s) | RustGIS (s) | RustGIS faster than QGIS command | "
               "... than QGIS algorithm | CPU s QGIS / RustGIS | Peak MiB QGIS / RustGIS | Same result? |")
    out.append("|---|---:|---:|---:|---:|---:|---:|---:|---|")
    for row in data["results"]:
        q, r = row.get("qgis", {}), row.get("rgis", {})
        if q.get("status") != "ok" or r.get("status") != "ok":
            out.append(f"| {row['title']} | {q.get('status')} | | {r.get('status')} | | | | | |")
            continue
        out.append("| " + " | ".join([
            row["title"],
            fmt_s(q["elapsed"]),
            fmt_s(q.get("alg_elapsed")),
            fmt_s(r["elapsed"]),
            ratio(q["elapsed"], r["elapsed"]),
            ratio(q.get("alg_elapsed"), r["elapsed"]),
            f"{fmt_s(q['cpu'])} / {fmt_s(r['cpu'])}",
            f"{q['rss_mib']:.0f} / {r['rss_mib']:.0f}",
            parity(row.get("check")),
        ]) + " |")
    out.append("")
    return "\n".join(out)


def main():
    parts = ["# RustGIS x QGIS benchmark results", ""]
    for p in sys.argv[1:]:
        with open(p) as f:
            parts.append(table(json.load(f)))
    parts.append("Where each test comes from:")
    parts.append("")
    for k, v in taskdefs.REFS.items():
        parts.append(f"- `{k}`: {v}")
    print("\n".join(parts))


if __name__ == "__main__":
    main()
