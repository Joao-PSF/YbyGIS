"""The saved inputs of each study still run and still give the volumes written in its report (studies/<id>/hindcast.json and scenarios.json)."""

import json
from datetime import datetime, timedelta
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
    end = {n: [p["value"] for p in store.series(req.project_id, rid, "source_volume", n)["points"] if p["value"] is not None][-1] for n in ("CAR", "BAT")}
    if req.scenario_id.startswith("2027-"):  # a 2027 scenario: scenarios.json
        report = json.loads((path.parent.parent / "scenarios.json").read_text(encoding="utf-8"))
        w = next(w for w in report["execucoes"] if req.scenario_id == f"2027-{w['operacao']}-{w['clima']}" and w["evaporacao_fator"] == 1)
        expected = {"CAR": w["carnaubal_fim_31dez"], "BAT": w["batalhao_fim_31dez"]}
    else:
        report = json.loads((path.parent.parent / "hindcast.json").read_text(encoding="utf-8"))
        start = req.start.date().isoformat()
        w = next(w for w in report["janelas"] if w["inicio"] == start and (req.scenario_id.startswith("teste") or req.scenario_id.endswith(f"-{w['captacao_ls']}ls")))
        expected = {"CAR": w["carnaubal"]["fim_simulado_hm3"], "BAT": w["batalhao"]["fim_simulado_hm3"]}
    for n in end:
        assert end[n] == pytest.approx(expected[n], abs=0.005), n


def test_2027_inputs_cover_the_whole_year():
    """A year of scenarios ends at 01/01/2028 00h: the state at that instant closes 31/12 (external review, 17/12/2026)."""
    files = sorted(STUDIES.glob("*/model/2027-*.json"))
    assert files
    for path in files:
        raw = json.loads(path.read_text(encoding="utf-8"))
        start = datetime.fromisoformat(raw["start"])
        assert start == datetime.fromisoformat("2027-01-01T00:00:00-03:00"), path.name
        assert start + timedelta(seconds=raw["simulation"]["duration_s"]) == datetime.fromisoformat("2028-01-01T00:00:00-03:00"), path.name
