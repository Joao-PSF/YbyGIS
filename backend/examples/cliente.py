"""Reference client of the YbyGIS Engine API (standard library only): one run, two consumers at the same time.

  uvicorn app.headless:app --host 127.0.0.1 --port 8010        # in another terminal, inside backend/
  python examples/cliente.py --dias 30

Consumer A listens to the events (SSE), drops the connection on purpose and resumes from its last cursor.
Consumer B asks for news by cursor (HTTP). At the end both must have rebuilt the same values, equal to the history and
to the exported table. Exit code 0 only if every check passes.
"""

import argparse
import csv
import io
import json
import os
import sys
import threading
import time
import urllib.request
import uuid
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))


class Client:
    def __init__(self, base: str, project: str, token: str = ""):
        self.root, self.headers = f"{base}/api/v1/projects/{project}", {"Authorization": f"Bearer {token}"} if token else {}

    def open(self, path: str, body=None, **headers):
        data = None if body is None else json.dumps(body).encode()
        h = {**self.headers, **({"Content-Type": "application/json"} if data else {}), **headers}
        return urllib.request.urlopen(urllib.request.Request(self.root + path, data, h, method="POST" if data else "GET"), timeout=60)

    def json(self, path: str, body=None, **headers):
        with self.open(path, body, **headers) as r:
            return json.load(r)

    def listen(self, run_id: str, after: int = 0):
        """Events by SSE, from the cursor on."""
        with self.open(f"/runs/{run_id}/stream", **({"Last-Event-ID": str(after)} if after else {})) as r:
            for line in r:
                if line.startswith(b"data: "):
                    yield json.loads(line[6:])

    def poll(self, run_id: str, after: int = 0):
        """The same events by repeated requests."""
        while True:
            page = self.json(f"/runs/{run_id}/events?after={after}&limit=200")
            yield from page["events"]
            after = page["next_cursor"]
            if page["done"]:
                return
            if not page["events"]:
                time.sleep(0.1)


class Consumer(threading.Thread):
    """Rebuilds the results from the events, dropping repeated ones."""

    def __init__(self, name: str, source, drop_after: int = 0):
        super().__init__(name=name)
        self.source, self.drop_after = source, drop_after
        self.cursor, self.repeated, self.gaps, self.reconnections = 0, 0, 0, 0
        self.values, self.arrivals, self.ended = {}, [], None

    def run(self):
        while not self.ended:
            for e in self.source(max(self.cursor - 3, 0) if self.reconnections else 0):  # overlap: duplicates must do no harm
                if e["sequence"] <= self.cursor:
                    self.repeated += 1
                    continue
                self.gaps += e["sequence"] != self.cursor + 1
                self.cursor = e["sequence"]
                for v in e.get("values", ()):
                    self.values[e["simulated_at"], v["element_kind"], v["element_id"], v["variable"]] = v["value"]
                if e["event"] == "results.available" and e["batch"]["completes_instant"]:
                    self.arrivals.append((time.time(), e["simulated_at"]))
                if e["event"] in ("run.completed", "run.cancelled", "run.failed"):
                    self.ended = (time.time(), e["event"])
                if self.drop_after and not self.reconnections and len(self.arrivals) >= self.drop_after:
                    break
            if not self.ended:
                self.reconnections += 1
                time.sleep(0.3)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://127.0.0.1:8010")
    p.add_argument("--token", default="")
    p.add_argument("--entrada", default=os.path.join(HERE, "rede_sintetica.json"))
    p.add_argument("--dias", type=int, default=30, help="duração simulada")
    a = p.parse_args()
    with open(a.entrada, encoding="utf-8") as f:
        req = json.load(f)
    req["simulation"]["duration_s"] = a.dias * 86400
    api = Client(a.url, req["project_id"], a.token)
    key = uuid.uuid4().hex
    run = api.json("/runs", req, **{"Idempotency-Key": key})
    again = api.json("/runs", req, **{"Idempotency-Key": key})
    rid = run["run_id"]
    sse = Consumer("eventos", lambda after: api.listen(rid, after), drop_after=20)
    http = Consumer("consulta", lambda after: api.poll(rid, after))
    for c in (sse, http):
        c.start()
    for c in (sse, http):
        c.join()
    with api.open(f"/runs/{rid}/export.csv") as r:
        table = {(x["simulated_at"], x["element_kind"], x["element_id"], x["variable"]): float(x["value"]) if x["value"] else None
                 for x in csv.DictReader(io.TextIOWrapper(r, "utf-8"))}
    history = {x["simulated_at"]: x["value"] for x in api.json(f"/runs/{rid}/series?variable=pressure&element_id=n17")["points"]}
    final = api.json(f"/runs/{rid}")
    end = datetime.fromisoformat(final["finished_at"]).timestamp()  # of the calculation, by the server's clock
    before = {c.name: sum(t < end for t, _ in c.arrivals) for c in (sse, http)}
    checks = {
        "repetir o pedido não criou outra execução": again["run_id"] == rid,
        "ao menos dois instantes chegaram antes do término": min(before.values()) >= 2,
        "o consumidor de eventos caiu e retomou": sse.reconnections >= 1 and sse.repeated > 0,
        "sem lacunas": sse.gaps == http.gaps == 0,
        "os dois consumidores reconstruíram os mesmos valores": sse.values == http.values,
        "iguais à exportação": sse.values == table,
        "iguais ao histórico": history == {k[0]: v for k, v in sse.values.items() if k[1:] == ("node", "n17", "pressure")},
    }
    print(json.dumps({"run_id": rid, "state": final["state"], "started_at": final["started_at"], "finished_at": final["finished_at"], "instantes": len(history), "valores": len(table),
                      "instantes_antes_do_fim": before, "eventos_repetidos_descartados": sse.repeated,
                      "segundos_entre_o_primeiro_resultado_e_o_fim_do_calculo": {c.name: round(end - c.arrivals[0][0], 3) for c in (sse, http)},
                      "verificacoes": checks}, ensure_ascii=False, indent=2))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
