from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class IncidentRecord(Base):
    __tablename__ = "incidents"
    __table_args__ = (
        UniqueConstraint(
            "alert_fingerprint", "alert_started_at", name="uq_incidents_occurrence"
        ),
    )

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=uuid4,
    )

    alert_fingerprint: Mapped[str] = mapped_column(String(128))
    title: Mapped[str] = mapped_column(String(255))
    service: Mapped[str] = mapped_column(String(100))
    severity: Mapped[str] = mapped_column(String(50))
    summary: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String(30))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    alert_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    alert_ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    last_received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    alert_labels: Mapped[dict[str, str] | None] = mapped_column(
        JSONB,
        nullable=True,
    )

    alert_annotations: Mapped[dict[str, str] | None] = mapped_column(
        JSONB,
        nullable=True,
    )


class IncidentEventRecord(Base):
    __tablename__ = "incident_events"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    incident_id: Mapped[UUID] = mapped_column(ForeignKey("incidents.id"), index=True)
    status: Mapped[str] = mapped_column(String(30))
    outcome: Mapped[str] = mapped_column(String(30))
    alert_ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    alert_labels: Mapped[dict[str, str]] = mapped_column(JSONB)
    alert_annotations: Mapped[dict[str, str]] = mapped_column(JSONB)
