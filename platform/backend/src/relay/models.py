from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class AlertRecord(Base):
    __tablename__ = "alerts"
    __table_args__ = (
        UniqueConstraint("fingerprint", "started_at", name="uq_alerts_occurrence"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    fingerprint: Mapped[str] = mapped_column(String(128))
    title: Mapped[str] = mapped_column(String(255))
    service: Mapped[str] = mapped_column(String(100))
    severity: Mapped[str] = mapped_column(String(50))
    summary: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String(30))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    last_received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    labels: Mapped[dict[str, str] | None] = mapped_column(JSONB)
    annotations: Mapped[dict[str, str] | None] = mapped_column(JSONB)


class AlertEventRecord(Base):
    __tablename__ = "alert_events"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    alert_id: Mapped[UUID] = mapped_column(ForeignKey("alerts.id"), index=True)
    status: Mapped[str] = mapped_column(String(30))
    outcome: Mapped[str] = mapped_column(String(30))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    labels: Mapped[dict[str, str]] = mapped_column(JSONB)
    annotations: Mapped[dict[str, str]] = mapped_column(JSONB)
    deployment_evidence: Mapped[dict | None] = mapped_column(JSONB)


class InvestigationRecord(Base):
    __tablename__ = "investigations"
    __table_args__ = (
        CheckConstraint(
            "window_end > window_start AND window_end <= window_start + interval '24 hours'",
            name="ck_investigation_window",
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    title: Mapped[str] = mapped_column(String(255))
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    request_key: Mapped[UUID] = mapped_column(unique=True)
    request_hash: Mapped[str] = mapped_column(String(64))


class InvestigationAlertRecord(Base):
    __tablename__ = "investigation_alerts"
    investigation_id: Mapped[UUID] = mapped_column(
        ForeignKey("investigations.id"), primary_key=True
    )
    alert_id: Mapped[UUID] = mapped_column(
        ForeignKey("alerts.id"), primary_key=True, index=True
    )


class InvestigationRunRecord(Base):
    __tablename__ = "investigation_runs"
    __table_args__ = (
        UniqueConstraint(
            "investigation_id", "number", name="uq_investigation_run_number"
        ),
        CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed')",
            name="ck_run_status",
        ),
        Index(
            "uq_investigation_active_run",
            "investigation_id",
            unique=True,
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
        Index("ix_runs_queue", "status", "created_at"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    investigation_id: Mapped[UUID] = mapped_column(
        ForeignKey("investigations.id"), index=True
    )
    number: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(30), default="queued")
    request_key: Mapped[UUID] = mapped_column(unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    worker_token: Mapped[UUID | None] = mapped_column()
    input_snapshot: Mapped[dict] = mapped_column(JSONB)
    model: Mapped[str | None] = mapped_column(String)
    usage: Mapped[dict | None] = mapped_column(JSONB)
    analysis: Mapped[str | None] = mapped_column(String)
    error: Mapped[dict | None] = mapped_column(JSONB)


class InvestigationEvidenceRecord(Base):
    __tablename__ = "investigation_evidence"
    __table_args__ = (
        UniqueConstraint("run_id", "sequence", name="uq_run_evidence_sequence"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(
        ForeignKey("investigation_runs.id"), index=True
    )
    sequence: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(100))
    arguments: Mapped[dict] = mapped_column(JSONB)
    result: Mapped[dict | list | str | None] = mapped_column(JSONB)
    error: Mapped[dict | None] = mapped_column(JSONB)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
