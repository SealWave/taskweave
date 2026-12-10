"""HTTP boundary for typed bot drafts and immutable revisions.

These endpoints define reusable bots; execution remains in the separately
gated workflow runtime and is not exposed here.
"""

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from app.bots.contracts import BotDefinition
from app.bots.store import (
    create_bot_draft, get_bot_draft, get_bot_revision, list_bot_drafts, publish_bot_draft,
    update_bot_draft,
)


router = APIRouter(prefix="/api")


class CreateBotDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    definition: BotDefinition


class UpdateBotDraftRequest(CreateBotDraftRequest):
    expected_version: int = Field(ge=1)


class PublishBotDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)


@router.post("/typed-bots/drafts", status_code=201)
def create_typed_bot_draft(body: CreateBotDraftRequest):
    return create_bot_draft(body.definition)


@router.get("/typed-bots/drafts")
def read_typed_bot_drafts(limit: int = Query(20, ge=1, le=100), cursor: str | None = None):
    try:
        return list_bot_drafts(limit, cursor)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/typed-bots/drafts/{draft_id}")
def read_typed_bot_draft(draft_id: str):
    draft = get_bot_draft(draft_id)
    if draft is None:
        raise HTTPException(status_code=404, detail="Bot draft not found")
    return draft


@router.put("/typed-bots/drafts/{draft_id}")
def edit_typed_bot_draft(draft_id: str, body: UpdateBotDraftRequest):
    try:
        return update_bot_draft(draft_id, body.definition, body.expected_version)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/typed-bots/drafts/{draft_id}/publish", status_code=201)
def publish_typed_bot_draft(draft_id: str, body: PublishBotDraftRequest):
    try:
        return publish_bot_draft(draft_id, body.expected_version)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        status = 409 if "version conflict" in str(exc) else 422
        raise HTTPException(status_code=status, detail=str(exc)) from exc


@router.get("/typed-bots/revisions/{revision_id}")
def read_typed_bot_revision(revision_id: str):
    revision = get_bot_revision(revision_id)
    if revision is None:
        raise HTTPException(status_code=404, detail="Bot revision not found")
    return revision
