from datetime import datetime

from geoalchemy2 import Geometry
from sqlalchemy import BigInteger, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


class Dataset(Base):
    """A commercial property base (planilha, API, exemplo, PostgreSQL externo) and its display settings."""

    __tablename__ = "datasets"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(16))
    origin: Mapped[str | None] = mapped_column(Text)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    visible: Mapped[bool] = mapped_column(default=True)
    opacity: Mapped[float] = mapped_column(Float, default=1)
    color_mode: Mapped[str] = mapped_column(String(16), default="categoria")
    color: Mapped[str] = mapped_column(String(16), default="#2f7cf6")
    scope: Mapped[str] = mapped_column(String(16), default="mapa")
    display: Mapped[str] = mapped_column(String(16), default="agrupar")  # agrupar | pontos
    rev: Mapped[int] = mapped_column(Integer, default=1)  # bumped when records change (tile cache key)
    fingerprint: Mapped[str | None] = mapped_column(String(32), index=True)  # records hash at first upload


class Property(Base):
    __tablename__ = "properties"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"))
    matricula: Mapped[str] = mapped_column(Text)
    cat: Mapped[str] = mapped_column(String(16))
    categoria: Mapped[str | None] = mapped_column(Text)
    economias: Mapped[float | None] = mapped_column(Float)
    situacao: Mapped[str | None] = mapped_column(Text)
    consumo: Mapped[float | None] = mapped_column(Float)
    faturamento: Mapped[float | None] = mapped_column(Float)
    competencia: Mapped[str | None] = mapped_column(Text)
    comp_key: Mapped[str | None] = mapped_column(Text)  # YYYYMM when recognised, for "latest competência" sums
    extra: Mapped[dict | None] = mapped_column(JSONB)
    geom = mapped_column(Geometry("POINT", srid=4326, spatial_index=False), nullable=True)

    __table_args__ = (
        UniqueConstraint("dataset_id", "matricula", name="uq_properties_dataset_matricula"),
        Index("ix_properties_geom", "geom", postgresql_using="gist"),
        # migration 0001 also creates ix_properties_matricula_lower on lower(matricula) for prefix search
        Index("ix_properties_dataset_cat", "dataset_id", "cat"),
    )


class Zone(Base):
    __tablename__ = "zones"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    color: Mapped[str] = mapped_column(String(16))
    visible: Mapped[bool] = mapped_column(default=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    rev: Mapped[int] = mapped_column(Integer, default=1)  # server revision, bumped on every write
    geom = mapped_column(Geometry("POLYGON", srid=4326, spatial_index=False))

    __table_args__ = (Index("ix_zones_geom", "geom", postgresql_using="gist"),)


class ZoneTombstone(Base):
    """A deleted zone: stale browser copies of it are refused instead of re-created."""

    __tablename__ = "zone_tombstones"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    rev: Mapped[int] = mapped_column(Integer)
    deleted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Layer(Base):
    """Imported geographic layer (limits, sectors...). Features live in layer_features."""

    __tablename__ = "layers"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    visible: Mapped[bool] = mapped_column(default=True)
    opacity: Mapped[float] = mapped_column(Float, default=1)
    color: Mapped[str] = mapped_column(String(16), default="#e8ad42")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class LayerFeature(Base):
    __tablename__ = "layer_features"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    layer_id: Mapped[str] = mapped_column(ForeignKey("layers.id", ondelete="CASCADE"), index=True)
    properties: Mapped[dict | None] = mapped_column(JSONB)
    geom = mapped_column(Geometry("GEOMETRY", srid=4326, spatial_index=False))

    __table_args__ = (Index("ix_layer_features_geom", "geom", postgresql_using="gist"),)


class WorkspaceSettings(Base):
    """Project-level layer organisation (order, zones layer style, home view). Single project: key 'default'."""

    __tablename__ = "workspace"
    key: Mapped[str] = mapped_column(String(32), primary_key=True)
    settings: Mapped[dict] = mapped_column(JSONB, default=dict)
