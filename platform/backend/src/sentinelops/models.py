from uuid import UUID, uuid4
from datetime import datetime

from sqlalchemy import DateTime, String, func, Index, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.dialects.postgresql import JSONB

class Base(DeclarativeBase):
    pass

class IncidentRecord(Base):
    __tablename__ = "incidents"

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

    alert_labels: Mapped[dict[str, str] | None] = mapped_column(
        JSONB,
        nullable=True,
    )

    alert_annotations: Mapped[dict[str, str] | None] = mapped_column(
        JSONB,
        nullable=True,
    )

Index(
    "uq_incidents_active_fingerprint",
    IncidentRecord.alert_fingerprint,
    unique=True,
    postgresql_where=text("status <> 'resolved'"),
)

