"""Job listing, cancellation, and the SSE/polling event stream."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Body, Query, Request
from fastapi.responses import StreamingResponse

from service.wndownloader_service.api.deps import ContextDep
from service.wndownloader_service.api.schemas import (
    EventListOut,
    EventOut,
    JobDetailOut,
    JobEventOut,
    JobListOut,
    JobOut,
    RetryRequest,
)
from service.wndownloader_service.context import AppContext
from service.wndownloader_service.recovery import enqueue_job_retry

router = APIRouter(prefix="/api", tags=["jobs"])

EVENT_POLL_SECONDS = 0.5
EVENT_BATCH = 100


@router.get("/jobs", response_model=JobListOut)
def list_jobs(
    context: ContextDep,
    status: Annotated[str | None, Query(max_length=32)] = None,
    novel_id: Annotated[str | None, Query(max_length=64)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> JobListOut:
    """Return recent jobs, newest first, with optional filters."""
    rows, total = context.jobs.list_jobs(
        status=status, novel_id=novel_id, limit=limit, offset=offset
    )
    return JobListOut(
        items=[JobOut.from_row(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/jobs/{job_id}", response_model=JobDetailOut)
def get_job(
    job_id: str,
    context: ContextDep,
    after_id: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> JobDetailOut:
    """Return one job with its recent persisted events."""
    job = context.jobs.require(job_id)
    events = context.jobs.events(job_id, after_id=after_id, limit=limit)
    payload = JobOut.from_row(job).model_dump()
    return JobDetailOut(
        **payload,
        events=[JobEventOut.from_row(event) for event in events],
    )


@router.post("/jobs/{job_id}/cancel", response_model=JobOut, status_code=202)
def cancel_job(job_id: str, context: ContextDep) -> JobOut:
    """Request cooperative cancellation, or cancel a queued job immediately."""
    job = context.jobs.request_cancel(job_id)
    if job.status == "cancelled":
        context.events.append(
            "job_finished",
            novel_id=job.novel_id,
            job_id=job.id,
            data={
                "type": job.type,
                "status": "cancelled",
                "message": job.message,
            },
        )
    return JobOut.from_row(job)


@router.post("/jobs/{job_id}/retry", response_model=JobOut, status_code=202)
def retry_job(
    job_id: str,
    context: ContextDep,
    payload: Annotated[RetryRequest | None, Body()] = None,
) -> JobOut:
    """Retry a job's failed chapters, or resume an interrupted/cancelled job."""
    options = payload or RetryRequest()
    job = enqueue_job_retry(
        context,
        job_id,
        chapter_ids=options.chapter_ids,
        build=options.build,
    )
    return JobOut.from_row(job)


@router.get(
    "/events",
    response_model=EventListOut,
    responses={
        200: {
            "description": "SSE stream, or one JSON batch when poll=true.",
            "content": {
                "text/event-stream": {
                    "schema": {"type": "string"},
                }
            },
        }
    },
)
def stream_events(
    request: Request,
    context: ContextDep,
    after_id: Annotated[int, Query(ge=0)] = 0,
    poll: bool = False,
    once: bool = False,
):
    """Stream service events as SSE, or return one JSON batch when polling."""
    if poll:
        events = context.events.events_after(after_id, limit=EVENT_BATCH)
        last_id = events[-1].id if events else after_id
        return EventListOut(
            events=[EventOut.from_row(event) for event in events],
            last_id=last_id,
        )
    return StreamingResponse(
        _event_stream(request, context, after_id, once=once),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


async def _event_stream(
    request: Request,
    context: AppContext,
    after_id: int,
    *,
    once: bool,
) -> AsyncIterator[str]:
    last_id = after_id
    yield "retry: 1000\n\n"
    while True:
        if await request.is_disconnected():
            return
        events = await asyncio.to_thread(
            context.events.events_after, last_id, limit=EVENT_BATCH
        )
        if events:
            for event in events:
                last_id = event.id
                data = EventOut.from_row(event).model_dump()
                yield (
                    f"id: {event.id}\n"
                    f"event: {event.type}\n"
                    f"data: {json.dumps(data, separators=(',', ':'))}\n\n"
                )
        else:
            yield ": ping\n\n"
        if once:
            return
        await asyncio.sleep(EVENT_POLL_SECONDS)
