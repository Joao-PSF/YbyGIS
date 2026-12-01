"""Read-only access to an external PostgreSQL (e.g. the commercial system's view).

The URL with credentials comes from YBY_EXTERNAL_DATABASE_URL on the server and is never returned to the client.
Every session is forced read-only, and only relations listed by the catalogue can be read.
"""

from fastapi import APIRouter, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from .config import settings

router = APIRouter(prefix="/api/external")
_engine: Engine | None = None


def engine() -> Engine:
    global _engine
    if not settings.external_database_url:
        raise HTTPException(404, "Nenhuma conexão PostgreSQL externa configurada no servidor (YBY_EXTERNAL_DATABASE_URL).")
    if _engine is None:
        _engine = create_engine(
            settings.external_database_url,
            pool_size=2,
            max_overflow=0,
            pool_pre_ping=True,
            connect_args={"options": "-c default_transaction_read_only=on -c statement_timeout=30000"},
        )
    return _engine


def fail(e: SQLAlchemyError) -> HTTPException:
    # the driver message may echo the host or user; keep only the error class
    return HTTPException(502, f"Falha na conexão externa ({type(getattr(e, 'orig', e)).__name__}).")


RELATIONS = """
SELECT table_schema AS schema, table_name AS name, table_type AS kind
FROM information_schema.tables
WHERE table_schema NOT IN ('pg_catalog', 'information_schema') AND table_schema NOT LIKE 'pg_%'
ORDER BY 1, 2
"""


@router.get("/status")
def status():
    if not settings.external_database_url:
        return {"configured": False, "ok": False}
    try:
        with engine().connect() as c:
            ro = c.execute(text("SHOW transaction_read_only")).scalar()
        return {"configured": True, "ok": True, "readOnly": ro == "on"}
    except SQLAlchemyError as e:
        return {"configured": True, "ok": False, "error": fail(e).detail}


@router.get("/relations")
def relations():
    try:
        with engine().connect() as c:
            return [dict(r._mapping) for r in c.execute(text(RELATIONS))]
    except SQLAlchemyError as e:
        raise fail(e)


@router.get("/relations/{schema}/{name}/rows")
def rows(schema: str, name: str, limit: int = Query(5000, ge=1)):
    """Rows of a listed table/view, for the import wizard (mapping, validation, then saved as a base)."""
    limit = min(limit, settings.external_max_rows)
    try:
        with engine().connect() as c:
            known = {(r.schema, r.name) for r in c.execute(text(RELATIONS))}
            if (schema, name) not in known:
                raise HTTPException(404, "Tabela ou view não encontrada na conexão externa.")
            q = c.dialect.identifier_preparer
            result = c.execute(text(f"SELECT * FROM {q.quote(schema)}.{q.quote(name)} LIMIT :l"), {"l": limit + 1})
            headers = list(result.keys())
            data = [dict(r._mapping) for r in result]
    except SQLAlchemyError as e:
        raise fail(e)
    return {"headers": headers, "rows": jsonable_encoder(data[:limit]), "truncated": len(data) > limit}
