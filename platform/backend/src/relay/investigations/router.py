from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from relay.database import get_db
from relay.investigations.schemas import (
    CreateInvestigation,
    Evidence,
    Investigation,
    InvestigationDetail,
    RunDetail,
    RunSummary,
)
from relay.investigations.service import InvestigationService
from relay.models import (
    InvestigationAlertRecord,
    InvestigationEvidenceRecord,
    InvestigationRecord,
    InvestigationRunRecord,
)

router = APIRouter(prefix="/investigations", tags=["investigations"])
RequestKey = Annotated[UUID, Header(alias="Idempotency-Key")]


@router.post("", response_model=InvestigationDetail, status_code=202)
async def create(
    payload: CreateInvestigation,
    request_key: RequestKey,
    response: Response,
    session: AsyncSession = Depends(get_db),
):
    async with session.begin():
        service = InvestigationService(session)
        record = await service.create(payload, request_key)
        result = await service.representation(record, detail=True)
    response.headers["Location"] = f"/investigations/{record.id}"
    return result


@router.get("", response_model=list[Investigation])
async def list_investigations(
    alert_id: UUID | None = None, session: AsyncSession = Depends(get_db)
):
    service = InvestigationService(session)
    statement = select(InvestigationRecord)
    if alert_id is not None:
        statement = statement.join(InvestigationAlertRecord).where(
            InvestigationAlertRecord.alert_id == alert_id
        )
    records = list(
        await session.scalars(
            statement.order_by(
                InvestigationRecord.created_at.desc(), InvestigationRecord.id
            )
        )
    )
    return [await service.representation(record) for record in records]


@router.get("/{investigation_id}", response_model=InvestigationDetail)
async def get_investigation(
    investigation_id: UUID, session: AsyncSession = Depends(get_db)
):
    service = InvestigationService(session)
    return await service.representation(
        await service.get(investigation_id), detail=True
    )


@router.get("/{investigation_id}/runs", response_model=list[RunSummary])
async def list_runs(investigation_id: UUID, session: AsyncSession = Depends(get_db)):
    await InvestigationService(session).get(investigation_id)
    return list(
        await session.scalars(
            select(InvestigationRunRecord)
            .where(InvestigationRunRecord.investigation_id == investigation_id)
            .order_by(InvestigationRunRecord.number.desc())
        )
    )


@router.post("/{investigation_id}/runs", response_model=RunSummary, status_code=202)
async def rerun(
    investigation_id: UUID,
    request_key: RequestKey,
    session: AsyncSession = Depends(get_db),
):
    async with session.begin():
        return await InvestigationService(session).rerun(investigation_id, request_key)


async def find_run(session, investigation_id, run_id):
    record = await session.scalar(
        select(InvestigationRunRecord).where(
            InvestigationRunRecord.id == run_id,
            InvestigationRunRecord.investigation_id == investigation_id,
        )
    )
    if record is None:
        raise HTTPException(404, "Investigation run not found")
    return record


@router.get("/{investigation_id}/runs/{run_id}", response_model=RunDetail)
async def get_run(
    investigation_id: UUID, run_id: UUID, session: AsyncSession = Depends(get_db)
):
    return await find_run(session, investigation_id, run_id)


@router.get("/{investigation_id}/runs/{run_id}/evidence", response_model=list[Evidence])
async def get_evidence(
    investigation_id: UUID, run_id: UUID, session: AsyncSession = Depends(get_db)
):
    await find_run(session, investigation_id, run_id)
    return list(
        await session.scalars(
            select(InvestigationEvidenceRecord)
            .where(InvestigationEvidenceRecord.run_id == run_id)
            .order_by(InvestigationEvidenceRecord.sequence)
        )
    )
