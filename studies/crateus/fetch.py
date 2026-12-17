"""Download the public series used by the Crateús triage into raw/ (not versioned) and record them in sources.json.

    python studies/crateus/fetch.py

raw/ is never overwritten: delete it to download again. The portals revise readings, so a new download may have another hash.
"""
import datetime as dt
import hashlib
import json
import urllib.request
from pathlib import Path

HERE = Path(__file__).parent
PORTAL = "https://www.hidro.ce.gov.br"
COMMITTEE = "http://www.cbhsertoesdecrateus.com.br/wp-content/uploads"
RESERVOIRS = {"carnaubal": 53, "batalhao": 202, "flor-do-campo": 172, "realejo": 54, "araras": 31}
UNTIL = "2026-12-17"
FILES = {
    **{f"{n}-cav.json": f"{PORTAL}/reservatorio-cav?reservatorio_id={i}" for n, i in RESERVOIRS.items()},
    **{f"{n}-serie.json": f"{PORTAL}/reservatorio-series?reservatorio_id={i}&data_ini=1990-01-01&data_fim={UNTIL}" for n, i in RESERVOIRS.items()},
    "plano-de-secas.pdf": "https://www.cogerh.com.br/wp-content/uploads/planosgestaodesecas/Plano%20de%20Gesta%CC%83o%20Proativa%20de%20Secas%20-%20Hidrossistema%20Carnaubal-%20final.pdf",
    "resolucao-01-2025.pdf": f"{COMMITTEE}/2025/06/Resolucao-01.2025-CBHSC-Comite-aprova-vazoes-da-operacao-2025.2-11.06.2025.pdf",
    "resolucao-01-2026.pdf": f"{COMMITTEE}/2026/08/Resolucao-01.2026-CBHSC-Comite-aprova-vazoes-da-operacao-2026.2-02.07.2026.pdf",
    "ata-24-extraordinaria.pdf": f"{COMMITTEE}/2026/08/Ata-da-24a-reuniao-extraordinaria-do-CBHSC.pdf",
}


def main() -> None:
    raw = HERE / "raw"
    raw.mkdir(exist_ok=True)
    out = []
    for name, url in FILES.items():
        p = raw / name
        if not p.exists():
            with urllib.request.urlopen(url, timeout=120) as r:
                data = r.read()
            if name.endswith(".pdf") != data.startswith(b"%PDF"):
                raise SystemExit(f"{url}: o conteúdo não é o esperado")
            p.write_bytes(data)
        out.append({"file": name, "url": url, "accessed": dt.date.fromtimestamp(p.stat().st_mtime).isoformat(), "bytes": p.stat().st_size, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()})
    (HERE / "sources.json").write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
