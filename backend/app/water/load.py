"""Load official data for YbyGIS Águas. From backend/:

  .venv\\Scripts\\python -m app.water.load basins      # BHO6 ottobasins + IBGE states
  .venv\\Scripts\\python -m app.water.load rivers      # BHO6 main drainage (needs the ANA hosted service online)
  .venv\\Scripts\\python -m app.water.load stations    # SNIRH station inventory inside the basins
  .venv\\Scripts\\python -m app.water.load drought [N] # Monitor de Secas: list every map, store the N most recent
Each step is idempotent (upserts) and prints what it stored.
"""

import json
import logging
import sys
import time

from ..db import engine


def main(args: list[str]) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    step = args[0] if args else "basins"
    t = time.perf_counter()
    with engine.begin() as c:
        if step == "basins":
            from .bho import import_basins

            out = import_basins(c)
        elif step == "rivers":
            from .bho import import_rivers

            out = import_rivers(c, args[1:] or None)
        elif step == "names":
            from .bho import name_from_stations

            out = name_from_stations(c)
        elif step == "stations":
            from .stations import import_stations

            out = import_stations(c)
        elif step == "validate":
            from .validate import validate_stations

            out = validate_stations(c, args[1:] or ["MA", "PI", "TO"])
        elif step == "drought":
            from .drought import sync_catalogue, import_month

            out = sync_catalogue(c)
            for y, m in out["latest"][: int(args[1]) if len(args) > 1 else 3]:
                out.setdefault("imported", []).append(import_month(c, y, m))
        else:
            raise SystemExit(__doc__)
    print(json.dumps({"step": step, "seconds": round(time.perf_counter() - t, 1), **out}, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main(sys.argv[1:])
