"""Pydantic schemas for participant-scoped marketplace messaging."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ConversationCreateRequest(BaseModel):
    booking_id: uuid.UUID | None = None
    enquiry_id: uuid.UUID | None = None
    professional_id: uuid.UUID | None = None


class ConversationParticipantResponse(BaseModel):
    user_id: uuid.UUID
    participant_role: str
    full_name: str | None = None


class MessageCreateRequest(BaseModel):
    message_type: Literal["text", "image", "quotation", "booking_update", "system"] = "text"
    content: str = Field(..., min_length=1, max_length=4000)
    attachment_id: uuid.UUID | None = None


class MessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    conversation_id: uuid.UUID
    sender_id: uuid.UUID
    message_type: str
    content: str
    attachment_id: uuid.UUID | None = None
    read_at: datetime | None = None
    created_at: datetime


class ConversationResponse(BaseModel):
    id: uuid.UUID
    enquiry_id: uuid.UUID | None = None
    booking_id: uuid.UUID | None = None
    created_at: datetime
    participants: list[ConversationParticipantResponse] = []
    unread_count: int = 0
    last_message: MessageResponse | None = None
