"""Runs a queued run to its end, writing each instant as soon as it is reconciled."""

import logging

from .contract import RunRequest, issue
from .epanet import CAPABILITIES, MASS, UNBALANCED, EngineError, Model
from .store import DAILY, Store

log = logging.getLogger(__name__)
SUMS = ("withdrawn_m3", "requested_m3", "served_m3", "emitters_m3", "storage_change_m3", "residual_m3")


def execute(store: Store, project: str, run_id: str, stopping=lambda: False) -> str:
    """Returns the final state. Never raises: a failure becomes the state of the run."""
    try:
        req = RunRequest.model_validate(store.input(project, run_id))
        with Model(req) as m:
            engine = {**{k: CAPABILITIES[k] for k in ("engine", "version", "delivery")}, "settings": {**m.settings, "mass_balance_tolerance_pct": req.simulation.mass_balance_tolerance_pct, **({"exchange_step_s": m.step} if m.intakes else {})},
                      **({"source_engine": CAPABILITIES["source_engine"]} if req.sources else {}),
                      "result": {"variables": m.variables, "provenance": [p.model_dump(mode="json") for p in req.provenance],
                                 "fidelity": req.fidelity and req.fidelity.model_dump(mode="json"),
                                 "water_uses": {u: sorted({x.kind for x in req.water_uses if x.use == u}) for u in m.shares},
                                 "sectors": [{"id": x.id, "name": x.name or x.id} for x in req.sectors]}}
            if not store.begin(run_id, m.elements(), engine, m.issues):
                return store.get(project, run_id)["state"]  # cancelled while it waited
            totals, count, outside, unsolved, unmatched, step = dict.fromkeys(SUMS, 0.0), 0, 0, 0, 0, -1
            for x in m.run():
                unmatched += any(MASS in x.quality.get(k, ()) for k in DAILY)
                if x.balance:
                    count += 1
                    unsolved += any(UNBALANCED in q for q in x.quality.values())
                    outside += not x.balance["within_tolerance"]
                    for k in SUMS:
                        totals[k] += x.balance[k]
                pct = 100 * x.t / (req.simulation.duration_s or 1)
                if store.write(run_id, x, round(pct, 1) if pct // 5 > step else None) and x.t < req.simulation.duration_s:
                    store.finish(run_id, "cancelled")
                    return "cancelled"
                if stopping() and x.t < req.simulation.duration_s:
                    store.finish(run_id, "failed", errors=[issue("error", "interrupted", "O servidor parou durante o cálculo.")])
                    return "failed"
                step = max(step, pct // 5)
        store.finish(run_id, "completed", totals={**totals, "intervals": count, "intervals_outside_tolerance": outside, "intervals_unbalanced": unsolved, **({"source_days_unmatched": unmatched} if req.sources or req.rivers or req.wells else {})})
        return "completed"
    except EngineError as e:
        store.finish(run_id, "failed", errors=e.issues)
    except Exception:
        log.exception("run %s", run_id)
        store.finish(run_id, "failed", errors=[issue("error", "internal", "Falha interna do motor; detalhes no registro do servidor.")])
    return "failed"
