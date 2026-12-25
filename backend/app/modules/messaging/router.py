"""Participant-scoped conversation and message HTTP endpoints."""

import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import commit_and_dispatch, get_db
from app.core.rate_limit import get_user_or_ip_key, limiter
from app.core.responses import success_response
from app.modules.identity.models import User
from app.modules.identity.router import get_current_user
from app.modules.messaging.schemas import ConversationCreateRequest, MessageCreateRequest
from app.modules.messaging.service import MessagingService

router = APIRouter(prefix="/conversations", tags=["Messaging"])


@router.post("", status_code=status.HTTP_201_CREATED)
@limiter.limit("30/hour", key_func=get_user_or_ip_key)
async def create_conversation(
    request: Request,
    req: ConversationCreateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    conv = await MessagingService.create_or_get_conversation(db, current_user, req)
    await commit_and_dispatch(db)
    return success_response(data=conv.model_dump(mode="json"), status_code=status.HTTP_201_CREATED)


@router.get("")
async def list_conversations(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    convs = await MessagingService.list_conversations(
        db, current_user, limit=limit, offset=offset
    )
    return success_response(data=[c.model_dump(mode="json") for c in convs])


@router.get("/{conversation_id}/messages")
async def list_conversation_messages(
    conversation_id: uuid.UUID,
    mark_read: bool = Query(True),
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    messages = await MessagingService.list_messages(
        db,
        conversation_id,
        current_user,
        mark_read=mark_read,
        limit=limit,
        offset=offset,
    )
    if mark_read:
        await commit_and_dispatch(db)
    return success_response(data=[m.model_dump(mode="json") for m in messages])


@router.post("/{conversation_id}/messages", status_code=status.HTTP_201_CREATED)
@limiter.limit("60/minute", key_func=get_user_or_ip_key)
async def post_conversation_message(
    request: Request,
    conversation_id: uuid.UUID,
    req: MessageCreateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    msg = await MessagingService.post_message(db, conversation_id, current_user, req)
    await commit_and_dispatch(db)
    return success_response(data=msg.model_dump(mode="json"), status_code=status.HTTP_201_CREATED)
