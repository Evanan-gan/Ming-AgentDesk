#!/usr/bin/env python3
"""Read-only experiment scan, executed ON a remote server via `ssh host <python> -` (Linux or Windows).

Touches nothing: lists processes, reads small state/marker files, prints one JSON line.
Discovery = this project's running processes  ∪  state/marker files changed in the last 72 h.
"""
import json
import os
import re
import subprocess
import time

WIN = os.name == "nt"
if WIN:  # lowest scheduling priority, like `nice -n 19` on Linux
    try:
        import ctypes
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x00000040)  # IDLE_PRIORITY_CLASS
    except Exception:
        pass
HOME = os.path.expanduser("~").replace("\\", "/")
NOW = time.time()
RECENT = 72 * 3600
BUDGET = 25.0  # seconds for the file walk on Windows (no `find`)
STOPSET = {"run", "logs", "log", "results", "private", "records", "scripts", "state", "control",
           "output", "outputs", "ckpt", "checkpoints", "data", "cache", "bases", "qualification", "reports"}
HEAVY = {"ckpt", "checkpoints", "data", "cache", "__pycache__", ".git", "node_modules", "datasets", "weights",
         "probs", "preds", "predictions", "features", "emissions", "bank", "deps", "site-packages", "figures"}
KEEP = ("experiments", "runs", "workspace", "projects")
MARK = re.compile(r"(state.*\.json|.*-state\.json|.*DONE.*|.*\.done|STOP|.*\.STOP)$", re.I)


def norm(p):
    return p.replace("\\", "/").rstrip("/")


def roots():
    env_roots = [x.strip() for x in os.environ.get("DESK_SCAN_ROOTS", "").split(os.pathsep) if x.strip()]
    cands = env_roots or [f"{HOME}/Workspace", f"{HOME}/experiments", f"{HOME}/projects"]
    return [p for p in dict.fromkeys(cands) if os.path.isdir(p)]


ROOTS = roots()


def exp_of(path):
    """Map any file path (dirs: pass 'dir/x') to its experiment directory."""
    parts = norm(path).split("/")
    if "experiments" in parts:
        i = len(parts) - 1 - parts[::-1].index("experiments")
        base, rest = parts[: i + 1], parts[i + 1:]
    else:
        root = next((r for r in ROOTS if norm(path).startswith(r + "/")), None)
        if root is None:
            m = re.match(rf"({re.escape(HOME)}/data/[^/]+)", norm(path))
            return m.group(1) if m else None
        base, rest = root.split("/"), norm(path)[len(root) + 1:].split("/")
    keep = []
    for c in rest[:-1]:
        if c in STOPSET or c.startswith(("run-", "run_", "logs", "log_", "log-", "results", "outputs")) or len(keep) >= 3:
            break
        keep.append(c)
    return "/".join(base + keep) if keep else None


def short_name(path):
    if "/experiments/" in path:
        return path.split("/experiments/")[-1]
    for r in ROOTS:
        if path.startswith(r + "/"):
            return path[len(r) + 1:]
    return path.replace(HOME + "/data/", "")


def gpu_info():
    out, gpus = {}, []
    try:
        r = subprocess.run(["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=10)
        for ln in r.stdout.splitlines():
            p = [x.strip() for x in ln.split(",")]
            if len(p) >= 2 and p[0].isdigit() and p[1].replace(".", "").isdigit():
                out[int(p[0])] = int(float(p[1]))
        r = subprocess.run(["nvidia-smi", "--query-gpu=index,utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=10)
        for ln in r.stdout.splitlines():
            p = [x.strip() for x in ln.split(",")]
            if len(p) == 4:
                gpus.append({"i": int(p[0]), "util": int(float(p[1])), "mem": int(float(p[2])), "total": int(float(p[3]))})
    except Exception:
        pass
    return out, gpus


def _procs_linux():
    uid = os.getuid()
    hz = os.sysconf("SC_CLK_TCK")
    with open("/proc/uptime") as fh:
        uptime = float(fh.read().split()[0])
    res = []
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            if os.stat(f"/proc/{pid}").st_uid != uid:
                continue
            with open(f"/proc/{pid}/cmdline", "rb") as fh:
                cmd = fh.read().replace(b"\0", b" ").decode(errors="replace").strip()
            if not cmd or not re.search(r"\bpython|\.py\b|\.sh\b|bash ", cmd):
                continue
            cwd = os.readlink(f"/proc/{pid}/cwd")
            with open(f"/proc/{pid}/stat") as fh:
                start = int(fh.read().rsplit(")", 1)[1].split()[19]) / hz
        except (OSError, ValueError, IndexError):
            continue
        res.append({"pid": int(pid), "cmd": cmd, "age": int(uptime - start), "paths": [cwd] + re.findall(r"(/[^\s'\"]+)", cmd)})
    return res


def _procs_windows():
    ps = ("Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' } | "
          "Select-Object ProcessId,CommandLine,@{n='Age';e={[int]((Get-Date)-$_.CreationDate).TotalSeconds}} | ConvertTo-Json -Compress")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=30)
        rows = json.loads(r.stdout or "[]")
    except Exception:
        return []
    if isinstance(rows, dict):
        rows = [rows]
    res = []
    for row in rows:
        cmd = row.get("CommandLine") or ""
        if not cmd or os.getpid() == row.get("ProcessId") or cmd.rstrip().endswith(" -"):
            continue
        paths = [norm(p) for p in re.findall(r"[A-Za-z]:[\\/][^\"\s]+", cmd)]
        res.append({"pid": int(row["ProcessId"]), "cmd": cmd, "age": int(row.get("Age") or 0), "paths": paths})
    return res


def procs():
    res = []
    for p in (_procs_windows() if WIN else _procs_linux()):
        if not any(k in p["cmd"] or any(k in x for x in p["paths"]) for k in KEEP):
            continue
        exp = None
        for c in p["paths"]:
            c = norm(c)
            if WIN or "/data/" in c:
                exp = exp_of(c if os.path.splitext(c)[1] else c + "/x")
                if exp:
                    break
        if exp:
            res.append({"pid": p["pid"], "exp": exp, "age": p["age"], "cmd": p["cmd"][:160]})
    return res


def recent_files(extra_dirs):
    """(mtime, path) of recent state/marker files."""
    if not WIN:
        if not ROOTS:
            return []
        try:
            r = subprocess.run(["find", *ROOTS, "-maxdepth", "9", "(", "-name", "*state*.json", "-o", "-name", "*DONE*", "-o", "-name", "*.done",
                                "-o", "-name", "STOP", "-o", "-name", "*.STOP", ")", "-mmin", f"-{RECENT // 60}", "-printf", "%T@ %p\\n"],
                               capture_output=True, text=True, timeout=25)
        except Exception:
            return []
        out = []
        for ln in r.stdout.splitlines():
            t, _, p = ln.partition(" ")
            try:
                out.append((float(t), p))
            except ValueError:
                pass
        return out
    out, t0 = [], time.time()
    for root in list(dict.fromkeys(ROOTS + extra_dirs)):
        base_depth = root.count("/")
        for dp, dns, fns in os.walk(root):
            if time.time() - t0 > BUDGET:
                return out
            d = norm(dp)
            if d.count("/") - base_depth >= 7:
                dns[:] = []
            dns[:] = [x for x in dns if x not in HEAVY and not x.startswith(".")]
            for f in fns:
                if MARK.match(f):
                    p = f"{d}/{f}"
                    try:
                        mt = os.path.getmtime(p)
                    except OSError:
                        continue
                    if NOW - mt < RECENT:
                        out.append((mt, p))
    return out


def parse_state(path):
    try:
        if os.path.getsize(path) > 2_000_000:
            return {}
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
    except Exception:
        return {}
    if not isinstance(d, dict):
        return {}

    def num(*keys):
        for k in keys:
            v = d.get(k)
            if isinstance(v, bool):
                continue
            if isinstance(v, (int, float)):
                return int(v)
            if isinstance(v, (list, dict)):
                return len(v)
        return None
    st = {
        "done": num("n_done", "done", "completed", "n_completed", "finished", "complete", "calibrated"),
        "total": num("total", "n_total", "n_jobs", "total_jobs", "jobs_total"),
        "failed": num("failed", "n_failed", "errors"),
        "running": len(d["running"]) if isinstance(d.get("running"), (list, dict)) else None,
        "status": next((str(d[k]) for k in ("status", "state", "phase", "stage") if isinstance(d.get(k), str)), None),
        "stop": bool(d.get("stop")) if "stop" in d else None,
    }
    return {k: v for k, v in st.items() if v is not None}


def main():
    gmap, gpus = gpu_info()
    ps = procs()
    files = recent_files(sorted({p["exp"] for p in ps}))
    exps = {}

    def E(path):
        return exps.setdefault(path, {"procs": [], "markers": [], "states": [], "last": 0.0, "jobDone": 0})

    for p in ps:
        p["gpu"] = gmap.get(p["pid"], 0)
        E(p["exp"])["procs"].append(p)
    for t, p in files:
        p = norm(p)
        exp = exp_of(p)
        if not exp:
            continue
        e = E(exp)
        e["last"] = max(e["last"], t)
        name = p.rsplit("/", 1)[-1]
        parent = p.rsplit("/", 1)[0]
        if name.endswith(".json"):
            e["states"].append((t, p))
        elif "STOP" in name.upper():
            e["markers"].append(("stop", t, p))
        elif parent in (exp, exp + "/run", exp + "/logs", exp + "/results") or name.upper().startswith("ALL"):
            e["markers"].append(("done", t, p))
        else:
            e["jobDone"] += 1
    out = []
    for path, e in exps.items():
        for sub in ("", "/run", "/logs", "/log"):
            try:
                for de in os.scandir(path + sub):
                    if de.is_file(follow_symlinks=False):
                        e["last"] = max(e["last"], de.stat().st_mtime)
            except OSError:
                pass
        state = {}
        if e["states"]:
            e["states"].sort(reverse=True)
            pick = next((p for _, p in e["states"] if p.endswith("/queue-state.json")), e["states"][0][1])
            state = parse_state(pick)
            state["file"] = pick[len(path) + 1:] if pick.startswith(path + "/") else pick
        done_m = [m for m in e["markers"] if m[0] == "done"]
        stop_m = [m for m in e["markers"] if m[0] == "stop"]
        nproc = len(e["procs"])
        idle_min = (NOW - e["last"]) / 60 if e["last"] else None
        gpu_mib = sum(p.get("gpu", 0) for p in e["procs"])
        fresh = idle_min is not None and idle_min <= 120
        if nproc and gpu_mib:
            status = "running" if fresh else "stalled"
        elif nproc:
            status = "running" if idle_min is not None and idle_min <= 60 else "waiting"
        elif done_m and (not stop_m or max(m[1] for m in done_m) >= max(m[1] for m in stop_m)):
            status = "done"
        elif stop_m or state.get("stop"):
            status = "stopped"
        elif state.get("failed"):
            status = "failed"
        else:
            status = "idle"
        out.append({
            "path": path, "name": short_name(path), "status": status, "nproc": nproc, "gpuMiB": gpu_mib,
            "oldestProcAge": max((p["age"] for p in e["procs"]), default=0),
            "procs": [{"pid": p["pid"], "age": p["age"], "gpu": p.get("gpu", 0), "cmd": p["cmd"]} for p in e["procs"][:8]],
            "state": state, "jobDone": e["jobDone"],
            "markers": [m[2][len(path) + 1:] if m[2].startswith(path + "/") else m[2] for m in e["markers"]][:6],
            "last": e["last"],
        })
    order = {"running": 0, "stalled": 0, "failed": 1, "done": 2, "waiting": 3, "stopped": 4, "idle": 5}
    out.sort(key=lambda x: (order[x["status"]], -x["last"]))
    print(json.dumps({"ok": True, "ts": NOW, "os": "windows" if WIN else "linux", "gpus": gpus, "experiments": out[:60]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
