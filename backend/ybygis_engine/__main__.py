"""Command line: validate, run and export without a server.

  python -m ybygis_engine validate examples/rede_sintetica.json
  python -m ybygis_engine run examples/rede_sintetica.json --db runs.sqlite --csv result.csv
"""

import argparse
import json
import sys

from pydantic import ValidationError

from .contract import RunRequest, issues_of
from .epanet import CAPABILITIES, EngineError, Model
from .runner import execute
from .store import Store


def show(x) -> None:
    print(json.dumps(x, ensure_ascii=False), flush=True)


def read(path: str) -> RunRequest | None:
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    try:
        return RunRequest.model_validate(raw)
    except ValidationError as e:
        show({"ok": False, "issues": issues_of(e, raw)})


def main(argv=None) -> int:
    for s in (sys.stdout, sys.stderr):  # the Windows console may not be UTF-8
        s.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="ybygis_engine", description="Motor de simulação do YbyGIS (EPANET 2.2), sem interface.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("capabilities", help="variáveis, unidades e limites do motor")
    v = sub.add_parser("validate", help="valida uma entrada")
    v.add_argument("input")
    r = sub.add_parser("run", help="executa uma entrada")
    r.add_argument("input")
    r.add_argument("--db", default="runs.sqlite", help="arquivo de resultados (criado se não existir)")
    r.add_argument("--csv", help="grava também a tabela de resultados")
    a = p.parse_args(argv)
    if a.cmd == "capabilities":
        show(CAPABILITIES)
        return 0
    req = read(a.input)
    if not req:
        return 2
    try:
        with Model(req) as m:
            if a.cmd == "validate":
                show({"ok": True, "issues": m.issues})
                return 0
    except EngineError as e:
        show({"ok": False, "issues": e.issues})
        return 2
    store = Store(a.db)
    run, _ = store.create(req)
    state = execute(store, req.project_id, run["run_id"])
    if a.csv:
        with open(a.csv, "w", encoding="utf-8", newline="") as f:
            f.writelines(store.csv(req.project_id, run["run_id"]))
    show(store.get(req.project_id, run["run_id"]))
    return 0 if state == "completed" else 1


if __name__ == "__main__":
    sys.exit(main())
