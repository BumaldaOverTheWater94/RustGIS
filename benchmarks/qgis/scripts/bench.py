#!/usr/bin/env python3
"""RustGIS x QGIS benchmark runner.

Runs each task in tasks.py with qgis_process and with rustgis-cli, as separate processes, and
records for every run: elapsed time, CPU time (user + system) and peak memory (max RSS), from
the kernel's accounting of the process (os.wait4). Then it summarises both outputs with
verify.py so the results can be checked against each other.

Usage:
  python3 bench.py --data DIR --rustgis PATH/rustgis-cli --qgis-env qgis4 \
                   [--size quick|full] [--profile desktop|laptop] [--reps 3] [--only id,id]

--profile laptop pins both programs to 2 cores (taskset) and runs RustGIS with --threads 2,
the two-core budget of the "laptop test" in RustGIS#4678.
Linux only (taskset, os.wait4, ru_maxrss in KiB).
"""
import argparse
import datetime as dt
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import tasks as taskdefs  # noqa: E402


def conda_env(env):
    """The environment variables of an activated micromamba/conda env, so qgis_process can be
    started directly (a wrapper process would hide its memory and CPU)."""
    exe = shutil.which("micromamba") or shutil.which("conda")
    if not exe:
        sys.exit("micromamba or conda is needed to find the QGIS environment")
    out = subprocess.run([exe, "run", "-n", env, "env", "-0"], capture_output=True, check=True).stdout
    e = dict(kv.split("=", 1) for kv in out.decode().split("\0") if "=" in kv)
    e["QT_QPA_PLATFORM"] = "offscreen"
    return e


def qgis_argv(qp, alg, params):
    argv = [qp, "run", alg]
    for k, v in params.items():
        if isinstance(v, bool):
            v = "true" if v else "false"
        if isinstance(v, list):
            for item in v:
                argv.append(f"--{k}={item}")
            continue
        argv.append(f"--{k}={v}")
    return argv


def rgis_argv(rg, spec, threads):
    if "argv" in spec:
        # After the subcommand's own arguments: `render` reads its first argument as the data.
        return [rg] + spec["argv"] + (["--threads", str(threads)] if threads else [])
    argv = [rg, "run"]
    if threads:
        argv += ["--threads", str(threads)]
    for d in spec["data"]:
        argv += ["--data", d]
    for c in spec["cmds"]:
        argv += ["--cmd", c]
    return argv


def measure(argv, env, timeout, log):
    """Run argv, return elapsed, cpu, max RSS (MiB) and exit status."""
    t0 = time.perf_counter()
    with open(log, "ab") as lf:
        lf.write(("\n$ " + " ".join(argv) + "\n").encode())
        lf.flush()
        p = subprocess.Popen(argv, env=env, stdout=lf, stderr=subprocess.STDOUT)
        deadline = t0 + timeout
        status = None
        ru = None
        while True:
            pid, st, r = os.wait4(p.pid, os.WNOHANG)
            if pid:
                status, ru = st, r
                break
            if time.perf_counter() > deadline:
                p.kill()
                _, st, r = os.wait4(p.pid, 0)
                return {"elapsed": None, "cpu": None, "rss_mib": None, "status": "timeout"}
            time.sleep(0.005)
    el = time.perf_counter() - t0
    p.returncode = os.waitstatus_to_exitcode(status)
    return {"elapsed": el, "cpu": ru.ru_utime + ru.ru_stime, "rss_mib": ru.ru_maxrss / 1024.0,
            "status": "ok" if p.returncode == 0 else f"exit {p.returncode}"}


def clean(path):
    for suffix in ("", "-wal", "-shm", ".aux.xml"):
        if os.path.exists(path + suffix):
            os.remove(path + suffix)


def summarise(runs):
    ok = [r for r in runs if r["status"] == "ok"]
    if not ok:
        return {"status": runs[-1]["status"] if runs else "not run"}
    med = lambda k: statistics.median(r[k] for r in ok)  # noqa: E731
    extra = {k: med(k) for k in ("alg_elapsed", "alg_cpu", "init_elapsed") if all(k in r for r in ok)}
    return {**extra, "status": "ok", "elapsed": med("elapsed"), "elapsed_min": min(r["elapsed"] for r in ok),
            "elapsed_max": max(r["elapsed"] for r in ok), "cpu": med("cpu"), "rss_mib": max(r["rss_mib"] for r in ok),
            "n": len(ok)}


def machine():
    cpu = ""
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                if line.startswith("model name"):
                    cpu = line.split(":", 1)[1].strip()
                    break
    except OSError:
        pass
    mem = 0
    try:
        with open("/proc/meminfo") as f:
            mem = int(f.readline().split()[1]) // 1024
    except OSError:
        pass
    return {"cpu": cpu, "cores": os.cpu_count(), "mem_mib": mem, "os": platform.platform()}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", default=os.path.join(HERE, "..", "results"))
    ap.add_argument("--rustgis", required=True, help="path to rustgis-cli (a release build)")
    ap.add_argument("--qgis-env", default="qgis4", help="micromamba/conda env with qgis_process")
    ap.add_argument("--size", choices=["quick", "full"], default="full")
    ap.add_argument("--profile", choices=["desktop", "laptop"], default="desktop")
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--warmup", type=int, default=1)
    ap.add_argument("--timeout", type=float, default=1800)
    ap.add_argument("--only", default="")
    ap.add_argument("--label", default="")
    ap.add_argument("--qgis-mode", choices=["pyqgis", "process"], default="pyqgis",
                    help="pyqgis: one PyQGIS process per run, timing the algorithm too (default); "
                         "process: qgis_process, start-up included only")
    a = ap.parse_args()

    data = os.path.abspath(a.data)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M")
    label = a.label or f"{stamp}-{a.profile}"
    run_dir = os.path.abspath(os.path.join(a.out, label))
    work = os.path.join(run_dir, "outputs")
    os.makedirs(work, exist_ok=True)
    log = os.path.join(run_dir, "runs.log")

    qenv = conda_env(a.qgis_env)
    qp = shutil.which("qgis_process", path=qenv.get("PATH"))
    qpy = shutil.which("python", path=qenv.get("PATH"))
    if not qp:
        sys.exit("qgis_process not found in the QGIS environment")
    renv = dict(os.environ)
    pin = []
    threads = None
    if a.profile == "laptop":
        pin = ["taskset", "-c", "0,1"]
        threads = 2
        qenv["GDAL_NUM_THREADS"] = "2"

    qver = subprocess.run([qp, "--version"], env=qenv, capture_output=True, text=True).stdout
    rev = subprocess.run(["git", "-C", os.path.dirname(os.path.abspath(a.rustgis)), "rev-parse", "--short", "HEAD"],
                         capture_output=True, text=True).stdout.strip()

    wanted = {s for s in a.only.split(",") if s}
    todo = [t for t in taskdefs.tasks(data, work)
            if (not wanted or t["id"] in wanted) and (a.size == "full" or t["size"] == "quick")]

    meta = {"qgis_mode": a.qgis_mode, "label": label, "date": dt.datetime.now().isoformat(timespec="seconds"), "profile": a.profile,
            "reps": a.reps, "warmup": a.warmup, "machine": machine(), "rustgis_commit": rev,
            "qgis_version": next((l for l in qgis_lines(qver) if l.startswith("QGIS")), qver.strip()[:80]),
            "versions": qgis_lines(qver)}
    results = []
    print(f"{len(todo)} tasks, profile {a.profile}, {a.reps} reps (+{a.warmup} warm-up) -> {run_dir}", flush=True)
    for t in todo:
        row = {"id": t["id"], "title": t["title"], "ref": t["ref"], "kind": t["kind"]}
        for side in ("qgis", "rgis"):
            out = t["out_q"] if side == "qgis" else t["out_r"]
            inproc = None
            if side == "qgis" and a.qgis_mode == "pyqgis":
                ppath = os.path.join(run_dir, "params.json")
                inproc = os.path.join(run_dir, "inproc.json")
                with open(ppath, "w") as f:
                    json.dump(t["qgis"][1], f)
                argv = pin + [qpy, os.path.join(HERE, "qgis_inproc.py"), t["qgis"][0], ppath, inproc]
                env = qenv
            elif side == "qgis":
                argv, env = pin + qgis_argv(qp, *t["qgis"]), qenv
            else:
                argv, env = pin + rgis_argv(a.rustgis, t["rgis"], threads), renv
            runs = []
            for i in range(a.warmup + a.reps):
                clean(out)
                if inproc and os.path.exists(inproc):
                    os.remove(inproc)
                r = measure(argv, env, a.timeout, log)
                if inproc and r["status"] == "ok":
                    try:
                        with open(inproc) as f:
                            r.update(json.load(f))
                    except (OSError, json.JSONDecodeError):
                        r["status"] = "no algorithm time"
                if i >= a.warmup:
                    runs.append(r)
                if r["status"] != "ok":
                    break
            row[side] = summarise(runs)
            row[side]["runs"] = runs
            print(f"  {t['id']:<16} {side:<5} {fmt(row[side])}", flush=True)
        ver = subprocess.run(["micromamba", "run", "-n", a.qgis_env, "python", "-I",
                              os.path.join(HERE, "verify.py"), t["out_q"], t["out_r"]],
                             capture_output=True, text=True)
        try:
            v = json.loads(ver.stdout)
            row["check"] = {"qgis": v.get(t["out_q"]), "rgis": v.get(t["out_r"])}
        except json.JSONDecodeError:
            row["check"] = {"error": ver.stderr[-500:]}
        results.append(row)
        with open(os.path.join(run_dir, "results.json"), "w") as f:
            json.dump({"meta": meta, "results": results}, f, indent=1)
    print("done:", os.path.join(run_dir, "results.json"))


def qgis_lines(text):
    return [l.strip() for l in text.splitlines() if l.strip()]


def fmt(s):
    if s.get("status") != "ok":
        return s.get("status", "?")
    alg = f"  (algorithm {s['alg_elapsed']:7.2f} s)" if "alg_elapsed" in s else ""
    return f"{s['elapsed']:8.2f} s  cpu {s['cpu']:8.2f} s  peak {s['rss_mib']:8.0f} MiB{alg}"


if __name__ == "__main__":
    main()
