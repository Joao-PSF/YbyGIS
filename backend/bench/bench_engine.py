"""Scale of the engine API: a real server on loopback, networks of several sizes, several clients.

  python bench/bench_engine.py [--json bench/engine_results.json]

For each case: time to the first batch, run time, bytes sent, peak memory of the server, latency of the queries, time to resume
from a cursor. Checks on the way that clients do not add calculations and that pages hold the same values as the whole.
"""

import argparse
import ctypes
import json
import os
import platform
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from importlib.util import find_spec

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NETS = os.path.join(find_spec("wntr").submodule_search_locations[0], "library", "networks")


def grid(n: int) -> str:
    """n × n junctions, one source at the corner; every second pipe of the columns is missing, as in a branched district."""
    j = [f"N{r}_{c} {10 + (r + c) % 7} 0.02 d" for r in range(n) for c in range(n)]
    p = [f"H{r}_{c} N{r}_{c} N{r}_{c + 1} 100 {600 if r == 0 else 200} 120" for r in range(n) for c in range(n - 1)]
    p += [f"V{r}_{c} N{r}_{c} N{r + 1}_{c} 100 {600 if c == 0 else 200} 120" for r in range(n - 1) for c in range(n) if c == 0 or (r + c) % 2]
    return "\n".join(["[JUNCTIONS]", *j, "[RESERVOIRS]", "R 90", "[PIPES]", "P0 R N0_0 100 900 130", *p, "[PATTERNS]", "d 0.6 0.8 1.2 1.4 1.1 0.9", "[OPTIONS]", "Units LPS", "Headloss H-W", "[END]", ""])


def request(project: str, inp: str, hours: int, out: int) -> dict:
    return {"schema_version": "1.0", "project_id": project, "system_id": "s", "model_revision": "r01", "scenario_id": "base", "start": "2027-01-01T00:00:00-03:00",
            "network": {"format": "epanet-inp", "inp": inp}, "simulation": {"duration_s": hours * 3600, "hydraulic_step_s": 900, "output_interval_s": out, "mass_balance_tolerance_pct": 5}}


class Api:
    def __init__(self, url: str):
        self.url = url

    def open(self, path: str, body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        return urllib.request.urlopen(urllib.request.Request(self.url + path, data, {"Content-Type": "application/json", **(headers or {})}), timeout=600)

    def get(self, path: str, body=None):
        with self.open(path, body) as r:
            return json.load(r)

    def timed(self, path: str, times: int = 5) -> tuple[float, int]:
        """Median in ms and bytes of the answer."""
        ms = []
        for _ in range(times):
            t = time.perf_counter()
            with self.open(path) as r:
                size = len(r.read())
            ms.append(1000 * (time.perf_counter() - t))
        return round(statistics.median(ms), 1), size


def follow(api: Api, path: str, out: dict, t0: float, values: bool = True, last_id: int = 0, only: str = ""):
    size, first = 0, None
    with api.open(f"{path}/stream?values={str(values).lower()}{only}", headers={"Last-Event-ID": str(last_id)}) as r:
        for line in r:
            size += len(line)
            if first is None and line.startswith(b"event: results.available"):
                first = time.perf_counter() - t0
            if line.startswith(b"id: "):
                out["sequence"] = int(line[4:])
    out |= {"first_s": first, "end_s": time.perf_counter() - t0, "bytes": size}


def peak_mb(pid: int) -> float | None:
    if sys.platform != "win32":
        with open(f"/proc/{pid}/status") as f:
            return round(int(next(x for x in f if x.startswith("VmHWM")).split()[1]) / 1024)

    class Counters(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_uint32), ("faults", ctypes.c_uint32), *((x, ctypes.c_size_t) for x in ("peak", "now", "a", "b", "c", "d", "e", "f"))]
    k, c = ctypes.windll.kernel32, Counters()
    k.OpenProcess.restype = ctypes.c_void_p
    k.K32GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(Counters), ctypes.c_uint32]
    h = k.OpenProcess(0x1000, False, pid)
    k.K32GetProcessMemoryInfo(h, ctypes.byref(c), ctypes.sizeof(c))
    k.CloseHandle(ctypes.c_void_p(h))
    return round(c.peak / 2**20)


def case(name: str, inp: str, hours: int, out: int, clients: int) -> dict:
    """A server of its own, so that the peak of memory belongs to the case."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        db = os.path.join(d, "r.sqlite")
        server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.headless:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"], cwd=BACKEND, env={**os.environ, "YBY_RUNS_DB": db, "YBY_MODE": "local"})
        try:
            api = Api(f"http://127.0.0.1:{port}/api/v1")
            for _ in range(200):
                try:
                    api.get("/engine")
                    break
                except (urllib.error.URLError, ConnectionError):
                    time.sleep(0.1)
            idle = peak_mb(real_pid(server.pid))
            t0 = time.perf_counter()
            rid = api.get("/projects/b/runs", request("b", inp, hours, out))["run_id"]
            accepted = time.perf_counter() - t0
            path = f"/projects/b/runs/{rid}"
            seen = [{} for _ in range(clients)]
            threads = [threading.Thread(target=follow, args=(api, path, x, t0)) for x in seen]
            [t.start() for t in threads]
            [t.join() for t in threads]
            run = api.get(path)
            assert run["state"] == "completed", run["errors"]
            assert len(api.get("/projects/b/runs")) == 1 and len({x["sequence"] for x in seen}) == 1  # one calculation, and everyone saw all of it
            light, two = {}, {}
            follow(api, path, two, time.perf_counter(), only="&variable=pressure&variable=flow")
            follow(api, path, light, time.perf_counter(), values=False)
            end = run["last_confirmed_at"].replace("+", "%2B")
            whole = api.get(f"{path}/instant?limit=50000")
            total = whole["total"]
            rows = whole["values"]
            while whole["next_offset"]:
                whole = api.get(f"{path}/instant?limit=50000&offset={whole['next_offset']}")
                rows += whole["values"]
            pages, at = [], 0
            while at is not None:
                p = api.get(f"{path}/instant?limit=997&offset={at}") if total < 20000 else api.get(f"{path}/instant?limit=9973&offset={at}")
                pages, at = pages + p["values"], p["next_offset"]
            assert pages == rows and len(rows) == total
            node = next(v["element_id"] for v in rows if v["variable"] == "pressure")
            t = time.perf_counter()
            api.get(f"{path}/summary?period=day")
            summary = 1000 * (time.perf_counter() - t)
            back: dict = {}
            t = time.perf_counter()
            follow(api, path, back, t, last_id=seen[0]["sequence"] - 3)
            n = api.get(f"{path}/map")
            instants = hours * 3600 // out + 1
            return {"case": name, "nodes": len(n["nodes"]), "links": len(n["links"]), "hours": hours, "output_s": out, "instants": instants, "values_per_instant": total, "clients": clients,
                    "accepted_s": round(accepted, 2), "calculation_s": round((datetime.fromisoformat(run["finished_at"]) - datetime.fromisoformat(run["started_at"])).total_seconds(), 2), "first_batch_s": round(min(x["first_s"] for x in seen), 2), "run_s": round(max(x["end_s"] for x in seen), 2),
                    "sent_mb_per_client": round(seen[0]["bytes"] / 2**20, 2), "sent_mb_pressure_and_flow": round(two["bytes"] / 2**20, 2), "sent_mb_without_values": round(light["bytes"] / 2**20, 2), "db_mb": round(sum(os.path.getsize(os.path.join(d, f)) for f in os.listdir(d)) / 2**20, 1),
                    "server_idle_mb": idle, "server_peak_mb": peak_mb(real_pid(server.pid)),
                    "map_variables_ms": api.timed(f"{path}/instant?variable=pressure&variable=flow&limit=50000&at={end}")[0], "series_ms": api.timed(f"{path}/series?variable=pressure&element_id={node}")[0],
                    "summary_first_ms": round(summary, 1), "summary_again_ms": api.timed(f"{path}/summary?period=day")[0], "resume_ms": round(1000 * back["end_s"], 1)}
        finally:
            stop(server)


def real_pid(pid: int) -> int:
    """In a Windows venv python.exe is a launcher: the server is its child."""
    if sys.platform != "win32":
        return pid
    out = subprocess.run(["powershell", "-NoProfile", "-Command", f"(Get-CimInstance Win32_Process -Filter 'ParentProcessId={pid}' | Where-Object Name -like 'python*').ProcessId"], capture_output=True, text=True).stdout.split()
    return int(out[0]) if out else pid


def stop(server: subprocess.Popen):
    child = real_pid(server.pid)
    if child != server.pid:
        subprocess.run(["taskkill", "/F", "/PID", str(child)], capture_output=True)
    server.kill()
    server.wait()


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    p.add_argument("--json")
    p.add_argument("--only")
    a = p.parse_args()
    inp = lambda n: open(os.path.join(NETS, f"{n}.inp"), encoding="utf-8", errors="replace").read()  # noqa: E731
    cases = [("Net3", inp("Net3"), 24, 900, 1), ("ky4", inp("ky4"), 24, 900, 1), ("ky4, 10 clientes", inp("ky4"), 24, 900, 10), ("Net6", inp("Net6"), 24, 900, 1),
             ("malha 100 × 100", grid(100), 24, 3600, 1), ("ky4, 30 dias", inp("ky4"), 720, 3600, 1)]
    out = {"python": platform.python_version(), "system": platform.platform(), "cpu": platform.processor(), "cores": os.cpu_count(), "hydraulic_step_s": 900, "cases": []}
    for c in cases:
        if a.only and a.only not in c[0]:
            continue
        out["cases"].append(case(*c))
        print(json.dumps(out["cases"][-1], ensure_ascii=False), flush=True)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
