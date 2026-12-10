"""HTTP routes for recoverable capture-session deletion."""

from fastapi import APIRouter, HTTPException

from app.captures.store import (
    CaptureConflict,
    CaptureNotFound,
    restore_capture,
    trash_capture,
)


router = APIRouter(prefix="/api")


@router.delete("/captures/{capture_id}")
def delete_capture(capture_id: str):
    try:
        return trash_capture(capture_id)
    except CaptureNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except CaptureConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/capture-trash/{trash_id}/restore")
def restore_capture_route(trash_id: str):
    try:
        return restore_capture(trash_id)
    except CaptureNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except CaptureConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
