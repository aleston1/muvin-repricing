from datetime import datetime, timezone

from sqlalchemy import (JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text,
                        create_engine, Index)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker, scoped_session


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Device(Base):
    """Último estado conocido de cada equipo (moto, batería o gabinete)."""
    __tablename__ = "devices"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)      # CAR-524072700300001
    kind: Mapped[str] = mapped_column(String(8), index=True)        # CAR / BMS / BOX
    sn: Mapped[str] = mapped_column(String(64), index=True)
    alias: Mapped[str | None] = mapped_column(String(80))           # nombre interno (ej. patente)
    vmoto_id: Mapped[int | None] = mapped_column(Integer)           # id en la API (para comandos)
    last_seen: Mapped[datetime | None] = mapped_column(DateTime)
    lat: Mapped[float | None] = mapped_column(Float)
    lon: Mapped[float | None] = mapped_column(Float)
    soc: Mapped[float | None] = mapped_column(Float)
    raw: Mapped[dict] = mapped_column(JSON, default=dict)           # último valor de cada campo
    state: Mapped[dict] = mapped_column(JSON, default=dict)         # decodificado
    info: Mapped[dict] = mapped_column(JSON, default=dict)          # datos de la API (modelo, etc.)
    messages: Mapped[int] = mapped_column(Integer, default=0)


class Message(Base):
    """Mensajes crudos tal cual llegan por MQTT (para pruebas y auditoría)."""
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    received_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    topic: Mapped[str] = mapped_column(String(200))
    device_name: Mapped[str | None] = mapped_column(String(80), index=True)
    payload: Mapped[str] = mapped_column(Text)


class Position(Base):
    """Historial de recorrido de las motos."""
    __tablename__ = "positions"
    id: Mapped[int] = mapped_column(primary_key=True)
    device_name: Mapped[str] = mapped_column(String(80))
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    speed: Mapped[float | None] = mapped_column(Float)
    soc: Mapped[float | None] = mapped_column(Float)
    __table_args__ = (Index("ix_positions_dev_at", "device_name", "at"),)


class Alarm(Base):
    __tablename__ = "alarms"
    id: Mapped[int] = mapped_column(primary_key=True)
    device_name: Mapped[str] = mapped_column(String(80), index=True)
    code: Mapped[str] = mapped_column(String(40))
    severity: Mapped[str] = mapped_column(String(10))
    label: Mapped[str] = mapped_column(String(200))
    first_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    acknowledged: Mapped[bool] = mapped_column(Boolean, default=False)


class Rider(Base):
    __tablename__ = "riders"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    phone: Mapped[str] = mapped_column(String(40), unique=True)
    pin_hash: Mapped[str] = mapped_column(String(256))
    nfc_code: Mapped[str | None] = mapped_column(String(40))        # tarjeta para el gabinete
    vehicle: Mapped[str | None] = mapped_column(String(80))         # Device.name de la moto
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    notes: Mapped[str | None] = mapped_column(Text)


class Swap(Base):
    """Intercambios de batería (se sincronizan desde la API de VMOTO)."""
    __tablename__ = "swaps"
    id: Mapped[int] = mapped_column(primary_key=True)               # id de VMOTO
    cabinet_sn: Mapped[str | None] = mapped_column(String(64), index=True)
    nfc_code: Mapped[str | None] = mapped_column(String(40), index=True)
    in_battery: Mapped[str | None] = mapped_column(String(64))
    out_battery: Mapped[str | None] = mapped_column(String(64))
    ok: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str | None] = mapped_column(String(80))
    result: Mapped[str | None] = mapped_column(Text)
    at: Mapped[str | None] = mapped_column(String(30))
    raw: Mapped[dict] = mapped_column(JSON, default=dict)


class CommandLog(Base):
    """Auditoría de cada comando enviado a motos y gabinetes."""
    __tablename__ = "commands"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    who: Mapped[str] = mapped_column(String(120))
    target: Mapped[str] = mapped_column(String(80))
    action: Mapped[str] = mapped_column(String(80))
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    ok: Mapped[bool] = mapped_column(Boolean, default=False)
    response: Mapped[str | None] = mapped_column(Text)


engine = None
Session = scoped_session(sessionmaker(expire_on_commit=False))


def init_db(url):
    global engine
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    kw = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kw["connect_args"] = {"check_same_thread": False}
    engine = create_engine(url, **kw)
    Session.configure(bind=engine)
    Base.metadata.create_all(engine)
    return engine
