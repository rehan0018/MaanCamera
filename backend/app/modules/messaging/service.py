"""Messaging service: participant-scoped conversations and messages."""

import contextlib
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import register_after_commit
from app.core.exceptions import (
    BusinessRuleViolationException,
    ForbiddenException,
    NotFoundException,
)
from app.integrations.notifications.mailer import send_email_notification
from app.modules.bookings.service import BookingService
from app.modules.enquiries.models import Enquiry, EnquiryRecipient
from app.modules.identity.models import User
from app.modules.messaging.schemas import (
    ConversationCreateRequest,
    ConversationParticipantResponse,
    ConversationResponse,
    MessageCreateRequest,
    MessageResponse,
)
from app.modules.platform.models import Conversation, ConversationParticipant, Message
from app.modules.portfolios.models import MediaAsset, Portfolio, Project
from app.modules.professionals.models import ProfessionalProfile


async def _load_conversation_for_user(
    db: AsyncSession, conversation_id: uuid.UUID, current_user: User
) -> tuple[Conversation, list[ConversationParticipant]]:
    conversation = await db.get(Conversation, conversation_id)
    if not conversation:
        raise NotFoundException("Conversation", conversation_id)

    participants = list(
        (
            await db.execute(
                select(ConversationParticipant).where(
                    ConversationParticipant.conversation_id == conversation.id
                )
            )
        )
        .scalars()
        .all()
    )
    participant_ids = {p.user_id for p in participants}
    if current_user.id not in participant_ids and current_user.role != "admin":
        raise ForbiddenException("You are not a participant in this conversation.")
    return conversation, participants


async def _build_conversation_responses(
    db: AsyncSession, conversations: list[Conversation], viewer_user_id: uuid.UUID
) -> list[ConversationResponse]:
    if not conversations:
        return []
    conv_ids = [c.id for c in conversations]

    participants = list(
        (
            await db.execute(
                select(ConversationParticipant).where(
                    ConversationParticipant.conversation_id.in_(conv_ids)
                )
            )
        )
        .scalars()
        .all()
    )
    user_ids = list({p.user_id for p in participants})
    user_names: dict[uuid.UUID, str | None] = {}
    if user_ids:
        rows = (
            await db.execute(select(User.id, User.full_name).where(User.id.in_(user_ids)))
        ).all()
        user_names = {row[0]: row[1] for row in rows}

    participants_by_conv: dict[uuid.UUID, list[ConversationParticipantResponse]] = {
        cid: [] for cid in conv_ids
    }
    for p in participants:
        participants_by_conv.setdefault(p.conversation_id, []).append(
            ConversationParticipantResponse(
                user_id=p.user_id,
                participant_role=p.participant_role,
                full_name=user_names.get(p.user_id),
            )
        )

    unread_rows = (
        await db.execute(
            select(Message.conversation_id, func.count(Message.id))
            .where(
                Message.conversation_id.in_(conv_ids),
                Message.sender_id != viewer_user_id,
                Message.read_at.is_(None),
            )
            .group_by(Message.conversation_id)
        )
    ).all()
    unread_map = {row[0]: int(row[1]) for row in unread_rows}

    all_msgs = list(
        (
            await db.execute(
                select(Message)
                .where(Message.conversation_id.in_(conv_ids))
                .order_by(Message.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    last_msg_map: dict[uuid.UUID, MessageResponse] = {}
    for msg in all_msgs:
        if msg.conversation_id not in last_msg_map:
            last_msg_map[msg.conversation_id] = MessageResponse.model_validate(msg)

    return [
        ConversationResponse(
            id=conv.id,
            enquiry_id=conv.enquiry_id,
            booking_id=conv.booking_id,
            created_at=conv.created_at,
            participants=participants_by_conv.get(conv.id, []),
            unread_count=unread_map.get(conv.id, 0),
            last_message=last_msg_map.get(conv.id),
        )
        for conv in conversations
    ]


class MessagingService:
    @staticmethod
    async def create_or_get_conversation(
        db: AsyncSession, current_user: User, req: ConversationCreateRequest
    ) -> ConversationResponse:
        if req.booking_id is None and req.enquiry_id is None:
            raise BusinessRuleViolationException(
                "Either booking_id or enquiry_id is required to start a conversation."
            )

        participant_specs: list[tuple[uuid.UUID, str]] = []
        enquiry_id: uuid.UUID | None = req.enquiry_id
        booking_id: uuid.UUID | None = req.booking_id

        if req.booking_id is not None:
            booking = await BookingService.get_booking_by_id(db, req.booking_id, current_user)
            if req.enquiry_id is not None and booking.enquiry_id is not None and req.enquiry_id != booking.enquiry_id:
                raise BusinessRuleViolationException(
                    "enquiry_id does not match the specified booking."
                )
            enquiry_id = booking.enquiry_id or req.enquiry_id
            prof = await db.get(ProfessionalProfile, booking.professional_id)
            if not prof:
                raise NotFoundException("ProfessionalProfile", booking.professional_id)
            existing = (
                await db.execute(select(Conversation).where(Conversation.booking_id == booking.id))
            ).scalar_one_or_none()
            if existing:
                return (await _build_conversation_responses(db, [existing], current_user.id))[0]
            participant_specs.append((booking.customer_id, "customer"))
            participant_specs.append((prof.owner_user_id, "professional"))
        else:
            assert enquiry_id is not None
            enquiry = await db.get(Enquiry, enquiry_id)
            if not enquiry:
                raise NotFoundException("Enquiry", enquiry_id)

            recipient_pro_ids = list(
                (
                    await db.execute(
                        select(EnquiryRecipient.professional_id).where(
                            EnquiryRecipient.enquiry_id == enquiry.id
                        )
                    )
                )
                .scalars()
                .all()
            )
            if not recipient_pro_ids:
                raise BusinessRuleViolationException("This enquiry has no recipients.")

            target_prof: ProfessionalProfile | None = None
            if req.professional_id is not None:
                if req.professional_id not in recipient_pro_ids:
                    raise BusinessRuleViolationException(
                        "Specified professional is not a recipient of this enquiry."
                    )
                target_prof = await db.get(ProfessionalProfile, req.professional_id)
            else:
                caller_pro = (
                    await db.execute(
                        select(ProfessionalProfile).where(
                            ProfessionalProfile.owner_user_id == current_user.id,
                            ProfessionalProfile.id.in_(recipient_pro_ids),
                        )
                    )
                ).scalar_one_or_none()
                if caller_pro is not None:
                    target_prof = caller_pro
                elif current_user.id == enquiry.customer_id or current_user.role == "admin":
                    if len(recipient_pro_ids) > 1:
                        raise BusinessRuleViolationException(
                            "professional_id is required when an enquiry has multiple recipient professionals."
                        )
                    target_prof = await db.get(ProfessionalProfile, recipient_pro_ids[0])
                else:
                    raise ForbiddenException("You are not authorized to open a conversation on this enquiry.")

            if not target_prof:
                raise NotFoundException("ProfessionalProfile", req.professional_id or enquiry.id)
            if current_user.role != "admin" and current_user.id not in (
                enquiry.customer_id,
                target_prof.owner_user_id,
            ):
                raise ForbiddenException("You are not authorized to open a conversation on this enquiry.")

            # Reuse an existing conversation between the same customer and professional on this enquiry
            existing_convs = list(
                (
                    await db.execute(
                        select(Conversation).where(
                            Conversation.enquiry_id == enquiry.id,
                            Conversation.booking_id.is_(None),
                        )
                    )
                )
                .scalars()
                .all()
            )
            for candidate in existing_convs:
                cp_users = set(
                    (
                        await db.execute(
                            select(ConversationParticipant.user_id).where(
                                ConversationParticipant.conversation_id == candidate.id
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                if enquiry.customer_id in cp_users and target_prof.owner_user_id in cp_users:
                    return (await _build_conversation_responses(db, [candidate], current_user.id))[0]

            participant_specs.append((enquiry.customer_id, "customer"))
            participant_specs.append((target_prof.owner_user_id, "professional"))

        if current_user.role == "admin" and all(uid != current_user.id for uid, _ in participant_specs):
            participant_specs.append((current_user.id, "admin"))

        conversation = Conversation(enquiry_id=enquiry_id, booking_id=booking_id)
        db.add(conversation)
        await db.flush()

        seen_users: set[uuid.UUID] = set()
        for uid, prole in participant_specs:
            if uid in seen_users:
                continue
            seen_users.add(uid)
            db.add(
                ConversationParticipant(
                    conversation_id=conversation.id,
                    user_id=uid,
                    participant_role=prole,
                )
            )
        await db.flush()
        return (await _build_conversation_responses(db, [conversation], current_user.id))[0]

    @staticmethod
    async def list_conversations(
        db: AsyncSession, current_user: User, *, limit: int = 50, offset: int = 0
    ) -> list[ConversationResponse]:
        if current_user.role == "admin":
            stmt = select(Conversation).order_by(Conversation.created_at.desc()).limit(limit).offset(offset)
        else:
            stmt = (
                select(Conversation)
                .join(
                    ConversationParticipant,
                    ConversationParticipant.conversation_id == Conversation.id,
                )
                .where(ConversationParticipant.user_id == current_user.id)
                .order_by(Conversation.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
        convs = list((await db.execute(stmt)).scalars().all())
        return await _build_conversation_responses(db, convs, current_user.id)

    @staticmethod
    async def list_messages(
        db: AsyncSession,
        conversation_id: uuid.UUID,
        current_user: User,
        *,
        mark_read: bool = True,
        limit: int = 100,
        offset: int = 0,
    ) -> list[MessageResponse]:
        conversation, _ = await _load_conversation_for_user(db, conversation_id, current_user)
        msgs = list(
            (
                await db.execute(
                    select(Message)
                    .where(Message.conversation_id == conversation.id)
                    .order_by(Message.created_at.asc())
                    .limit(limit)
                    .offset(offset)
                )
            )
            .scalars()
            .all()
        )
        if mark_read:
            now = datetime.now(UTC)
            changed = False
            for msg in msgs:
                if msg.sender_id != current_user.id and msg.read_at is None:
                    msg.read_at = now
                    changed = True
            if changed:
                await db.flush()
        return [MessageResponse.model_validate(m) for m in msgs]

    @staticmethod
    async def post_message(
        db: AsyncSession,
        conversation_id: uuid.UUID,
        current_user: User,
        req: MessageCreateRequest,
    ) -> MessageResponse:
        conversation, participants = await _load_conversation_for_user(
            db, conversation_id, current_user
        )
        if req.message_type == "system" and current_user.role != "admin":
            raise ForbiddenException("Only platform admins may post system messages.")

        if req.attachment_id is not None:
            owner_row = (
                await db.execute(
                    select(ProfessionalProfile.owner_user_id)
                    .join(Portfolio, Portfolio.professional_id == ProfessionalProfile.id)
                    .join(Project, Project.portfolio_id == Portfolio.id)
                    .join(MediaAsset, MediaAsset.project_id == Project.id)
                    .where(MediaAsset.id == req.attachment_id)
                )
            ).scalar_one_or_none()
            if owner_row is None:
                raise NotFoundException("MediaAsset", req.attachment_id)
            if current_user.role != "admin" and owner_row != current_user.id:
                raise ForbiddenException("You do not own this media attachment.")

        msg = Message(
            conversation_id=conversation.id,
            sender_id=current_user.id,
            message_type=req.message_type,
            content=req.content.strip(),
            attachment_id=req.attachment_id,
        )
        if not msg.content:
            raise BusinessRuleViolationException("Message content cannot be blank.")
        db.add(msg)
        await db.flush()

        recipient_ids = [p.user_id for p in participants if p.user_id != current_user.id]
        if recipient_ids:
            recipients = list(
                (await db.execute(select(User).where(User.id.in_(recipient_ids)))).scalars().all()
            )
            sender_label = current_user.full_name or "A MaanCamera member"
            preview = msg.content[:140]
            emails = [u.email for u in recipients if u.email]
            if emails:

                async def _notify_participants() -> None:
                    for email_addr in emails:
                        with contextlib.suppress(Exception):
                            await send_email_notification(
                                recipient=email_addr,
                                subject=f"New MaanCamera message from {sender_label}",
                                body=f"{sender_label} sent a message: {preview}",
                                event_type="new_message",
                            )

                register_after_commit(db, _notify_participants)

        return MessageResponse.model_validate(msg)
