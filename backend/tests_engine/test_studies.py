"""The saved inputs of each study still run and still give the volumes written in its report (studies/<id>/hindcast.json)."""

import json
from pathlib import Path

import pytest

from ybygis_engine.contract import RunRequest
from ybygis_engine.runner import execute

from .test_consistency import store  # noqa: F401
from .test_engine import BACKEND
from .test_source import real

STUDIES = Path(BACKEND).parent / "studies"
CASES = sorted(STUDIES.glob("*/model/*.json"))


@real
@pytest.mark.parametrize("path", CASES, ids=[f"{p.parent.parent.name}/{p.stem}" for p in CASES])
def test_study_input_reproduces_report(store, path):  # noqa: F811
    req = RunRequest.model_validate_json(path.read_text(encoding="utf-8"))
    rid = store.create(req)[0]["run_id"]
    assert execute(store, req.project_id, rid) == "completed", store.get(req.project_id, rid)["errors"]
    report = json.loads((path.parent.parent / "hindcast.json").read_text(encoding="utf-8"))
    start = req.start.date().isoformat()
    w = next(w for w in report["janelas"] if w["inicio"] == start and (req.scenario_id.startswith("teste") or req.scenario_id.endswith(f"-{w['captacao_ls']}ls")))
    for node, name in (("CAR", "carnaubal"), ("BAT", "batalhao")):
        end = [p["value"] for p in store.series(req.project_id, rid, "source_volume", node)["points"] if p["value"] is not None][-1]
        assert end == pytest.approx(w[name]["fim_simulado_hm3"], abs=0.005), name
