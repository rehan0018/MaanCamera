"""Phase 1 workflow, payment concurrency/reconciliation, admin moderation, and notification tests."""

import asyncio
import hashlib
import hmac
import json
import uuid
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.integrations.notifications.mailer import get_test_outbox
from app.modules.bookings.models import Booking
from app.modules.payments.models import Payment, PaymentEvent
from app.modules.portfolios.models import MediaAsset
from app.workers.celery_app import celery_app, process_media_asset_with_storage
from tests.conftest import csrf_headers
from tests.test_phase0_security_and_payments import _FakeS3Client, _sample_jpeg_bytes


@pytest.mark.asyncio
async def test_draft_project_publish_workflow_and_portfolio_auto_provision(
    client: AsyncClient, db_session: AsyncSession, seed_users
):
    cat = seed_users["category"]
    await client.post(
        "/auth/register",
        json={
            "full_name": "Kiran Rao",
            "email": "kiran.draft@example.com",
            "password": "StrongPass@2026!",
            "role": "professional",
        },
    )
    await client.post(
        "/auth/login",
        json={"email": "kiran.draft@example.com", "password": "StrongPass@2026!"},
    )
    prof_res = await client.post(
        "/professionals",
        json={"display_name": "Kiran Wedding Films", "base_city": "Pune", "state": "Maharashtra"},
        headers=csrf_headers(client),
    )
    assert prof_res.status_code == 201
    prof_id = prof_res.json()["data"]["id"]

    # Default portfolio is auto-provisioned and reachable via GET /portfolios/me
    ports_res = await client.get("/portfolios/me")
    assert ports_res.status_code == 200
    portfolios = ports_res.json()["data"]
    assert len(portfolios) == 1
    portfolio_id = portfolios[0]["id"]

    # Completing onboarding service promotes profile to public
    svc_res = await client.post(
        "/professionals/me/services",
        json={"category_id": str(cat.id), "name": "Wedding Highlight Reel", "starting_price_minor": 4000000},
        headers=csrf_headers(client),
    )
    assert svc_res.status_code == 201

    # Creating a project defaults cleanly to draft; direct publish without public media fails
    bad_pub = await client.post(
        "/projects",
        json={
            "portfolio_id": portfolio_id,
            "category_id": str(cat.id),
            "title": "Empty Published Attempt",
            "publication_status": "published",
        },
        headers=csrf_headers(client),
    )
    assert bad_pub.status_code == 400

    draft_res = await client.post(
        "/projects",
        json={
            "portfolio_id": portfolio_id,
            "category_id": str(cat.id),
            "title": "Pune Palace Wedding Shoot",
            "style": "Candid",
            "location": "Pune",
        },
        headers=csrf_headers(client),
    )
    assert draft_res.status_code == 201
    project_id = draft_res.json()["data"]["id"]
    assert draft_res.json()["data"]["publication_status"] == "draft"

    # Non-owner cannot view draft project or publish without media
    pub_err = await client.patch(
        f"/projects/{project_id}",
        json={"publication_status": "published"},
        headers=csrf_headers(client),
    )
    assert pub_err.status_code == 400

    client.cookies.clear()
    assert (await client.get(f"/projects/{project_id}")).status_code == 403
    public_ports = await client.get(f"/professionals/{prof_id}/portfolios")
    assert public_ports.status_code == 200
    assert len(public_ports.json()["data"]) == 1

    # Owner attaches a public media asset -> publishes project -> visible publicly
    await client.post(
        "/auth/login",
        json={"email": "kiran.draft@example.com", "password": "StrongPass@2026!"},
    )
    up_res = await client.post(
        "/media/upload-url",
        json={"filename": "cover.jpg", "mime_type": "image/jpeg", "file_size_bytes": 2048, "is_public": True},
        headers=csrf_headers(client),
    )
    storage_key = up_res.json()["data"]["storage_key"]
    with patch("app.modules.portfolios.service.process_uploaded_media.delay"):
        comp_res = await client.post(
            "/media/complete",
            json={
                "project_id": project_id,
                "storage_key": storage_key,
                "mime_type": "image/jpeg",
                "file_size_bytes": 2048,
                "checksum": "a" * 32,
            },
            headers=csrf_headers(client),
        )
    assert comp_res.status_code == 200
    asset_id = comp_res.json()["data"]["id"]

    # Unprocessed (pending) public media MUST NOT allow project publishing yet (BE2-1)
    pending_pub = await client.patch(
        f"/projects/{project_id}",
        json={"publication_status": "published"},
        headers=csrf_headers(client),
    )
    assert pending_pub.status_code == 400

    # Once Celery media sanitization completes, publishing succeeds and asset becomes public
    asset_row = await db_session.get(MediaAsset, uuid.UUID(asset_id))
    assert asset_row is not None
    fake_s3 = _FakeS3Client({(settings.S3_BUCKET_PUBLIC_PORTFOLIOS, storage_key): _sample_jpeg_bytes()})
    process_media_asset_with_storage(asset_row, storage_key, fake_s3)
    await db_session.commit()

    pub_ok = await client.patch(
        f"/projects/{project_id}",
        json={"publication_status": "published"},
        headers=csrf_headers(client),
    )
    assert pub_ok.status_code == 200
    assert pub_ok.json()["data"]["publication_status"] == "published"

    client.cookies.clear()
    anon_proj = await client.get(f"/projects/{project_id}")
    assert anon_proj.status_code == 200
    assert len(anon_proj.json()["data"]["media_assets"]) == 1

    # Owner can delete asset and project
    await client.post(
        "/auth/login",
        json={"email": "kiran.draft@example.com", "password": "StrongPass@2026!"},
    )
    assert (await client.delete(f"/media/{asset_id}", headers=csrf_headers(client))).status_code == 200
    assert (await client.delete(f"/projects/{project_id}", headers=csrf_headers(client))).status_code == 200


@pytest.mark.asyncio
async def test_quotations_read_notifications_and_admin_verifications_reports(
    client: AsyncClient, db_session: AsyncSession, seed_users
):
    cat = seed_users["category"]
    prof_profile = seed_users["professional_profile"]

    # 1. Customer submits enquiry -> notifications outbox records enquiry_received
    await client.post("/auth/login", json={"email": "customer@example.com", "password": "CustomerPass@2026!"})
    enq_res = await client.post(
        "/enquiries",
        json={
            "category_id": str(cat.id),
            "title": "Portrait Shoot Notification Test",
            "description": "Need outdoor editorial portrait coverage.",
            "location": "Koregaon Park",
            "city": "Pune",
            "professional_ids": [str(prof_profile.id)],
        },
        headers=csrf_headers(client),
    )
    assert enq_res.status_code == 201
    enq_id = enq_res.json()["data"]["id"]
    assert any(m["event_type"] == "enquiry_received" for m in get_test_outbox())

    # 2. Pro submits quotation & private verification request
    await client.post(
        "/auth/login",
        json={"email": "pro@example.com", "password": "ProPass@2026!"},
        headers=csrf_headers(client),
    )
    quote_res = await client.post(
        "/quotations",
        json={
            "enquiry_id": enq_id,
            "total_amount_minor": 600000,
            "advance_amount_minor": 150000,
            "scope_of_work": "Editorial portrait session + color graded selects",
        },
        headers=csrf_headers(client),
    )
    assert quote_res.status_code == 201
    quot_id = quote_res.json()["data"]["id"]

    # Verify /quotations/me and /enquiries/{id}/quotations
    my_quotes = await client.get("/quotations/me")
    assert my_quotes.status_code == 200
    assert any(q["id"] == quot_id and q["enquiry_title"] == "Portrait Shoot Notification Test" for q in my_quotes.json()["data"])

    enq_quotes = await client.get(f"/enquiries/{enq_id}/quotations")
    assert enq_quotes.status_code == 200
    assert len(enq_quotes.json()["data"]) == 1

    up_ver = await client.post(
        "/media/upload-url",
        json={"filename": "pan.jpg", "mime_type": "image/jpeg", "file_size_bytes": 1024, "is_public": False},
        headers=csrf_headers(client),
    )
    ver_sub = await client.post(
        "/professionals/me/verifications",
        json={
            "document_type": "government_id",
            "document_storage_key": up_ver.json()["data"]["storage_key"],
            "notes": "Studio KYC ID",
        },
        headers=csrf_headers(client),
    )
    assert ver_sub.status_code == 201
    ver_id = ver_sub.json()["data"]["id"]

    # 3. Customer accepts -> pays -> completes -> submits review -> pro reports review
    await client.post(
        "/auth/login",
        json={"email": "customer@example.com", "password": "CustomerPass@2026!"},
        headers=csrf_headers(client),
    )
    acc = await client.post(f"/quotations/{quot_id}/accept", headers=csrf_headers(client))
    assert acc.status_code == 200
    booking_id = acc.json()["data"]["booking"]["id"]

    ord_res = await client.post(
        "/payments/create-order",
        json={"booking_id": booking_id, "payment_type": "advance"},
        headers=csrf_headers(client),
    )
    payment_id = ord_res.json()["data"]["payment_id"]
    cap_res = await client.post(f"/payments/{payment_id}/mock-capture", headers=csrf_headers(client))
    assert cap_res.status_code == 200
    assert cap_res.json()["data"]["payment_status"] == "captured"

    # Completion rejected until full balance is captured (BE-016 / T-09)
    assert (await client.post(f"/bookings/{booking_id}/complete", headers=csrf_headers(client))).status_code == 400

    bal_res = await client.post(
        "/payments/create-order",
        json={"booking_id": booking_id, "payment_type": "balance"},
        headers=csrf_headers(client),
    )
    assert bal_res.status_code == 201
    bal_pid = bal_res.json()["data"]["payment_id"]
    assert (await client.post(f"/payments/{bal_pid}/mock-capture", headers=csrf_headers(client))).status_code == 200

    assert (await client.post(f"/bookings/{booking_id}/complete", headers=csrf_headers(client))).status_code == 200
    rev_res = await client.post(
        f"/bookings/{booking_id}/review",
        json={
            "overall_rating": 5.0,
            "work_quality_rating": 5.0,
            "communication_rating": 5.0,
            "punctuality_rating": 5.0,
            "value_rating": 5.0,
            "review_text": "Excellent collaboration and timely delivery.",
        },
        headers=csrf_headers(client),
    )
    assert rev_res.status_code == 201
    review_id = rev_res.json()["data"]["id"]

    rep_res = await client.post(
        f"/reviews/{review_id}/report",
        json={"reason": "inappropriate", "details": "Suspicious text review"},
        headers=csrf_headers(client),
    )
    assert rep_res.status_code == 201
    report_id = rep_res.json()["data"]["report_id"]

    # 4. Admin lists & decides verification + resolves report
    await client.post(
        "/auth/login",
        json={"email": "admin@example.com", "password": "AdminPass@2026!"},
        headers=csrf_headers(client),
    )
    ver_queue = await client.get("/admin/verifications?verification_status=pending")
    assert ver_queue.status_code == 200
    assert any(v["id"] == ver_id and "X-Amz-Signature=" in (v["document_access_url"] or "") for v in ver_queue.json()["data"])

    dec_res = await client.post(
        f"/admin/verifications/{ver_id}/decision",
        json={"decision": "verified", "notes": "KYC approved"},
        headers=csrf_headers(client),
    )
    assert dec_res.status_code == 200
    assert dec_res.json()["data"]["status"] == "verified"

    rep_queue = await client.get("/admin/reports?report_status=pending")
    assert rep_queue.status_code == 200
    assert any(r["id"] == report_id for r in rep_queue.json()["data"])

    res_rep = await client.post(
        f"/admin/reports/{report_id}/resolve",
        json={"action": "hide_content", "notes": "Hidden after review"},
        headers=csrf_headers(client),
    )
    assert res_rep.status_code == 200
    assert res_rep.json()["data"]["status"] == "action_taken"


@pytest.mark.asyncio
async def test_payments_concurrency_razorpay_webhooks_and_reconciliation(
    client: AsyncClient, db_session: AsyncSession, seed_users
):
    cat = seed_users["category"]
    prof_profile = seed_users["professional_profile"]

    await client.post("/auth/login", json={"email": "customer@example.com", "password": "CustomerPass@2026!"})
    enq = await client.post(
        "/enquiries",
        json={
            "category_id": str(cat.id),
            "title": "Razorpay Webhook & Reconcile Test",
            "description": "Concurrency, Razorpay webhook, partial multi-refunds, reconciliation.",
            "location": "Pune",
            "city": "Pune",
            "professional_ids": [str(prof_profile.id)],
        },
        headers=csrf_headers(client),
    )
    enq_id = enq.json()["data"]["id"]

    await client.post(
        "/auth/login",
        json={"email": "pro@example.com", "password": "ProPass@2026!"},
        headers=csrf_headers(client),
    )
    quot = await client.post(
        "/quotations",
        json={
            "enquiry_id": enq_id,
            "total_amount_minor": 1200000,
            "advance_amount_minor": 300000,
            "scope_of_work": "2-day wedding photo and highlight film",
        },
        headers=csrf_headers(client),
    )
    quot_id = quot.json()["data"]["id"]

    await client.post(
        "/auth/login",
        json={"email": "customer@example.com", "password": "CustomerPass@2026!"},
        headers=csrf_headers(client),
    )
    acc = await client.post(f"/quotations/{quot_id}/accept", headers=csrf_headers(client))
    booking_id = acc.json()["data"]["booking"]["id"]

    # Concurrent create-order requests produce a single pending order without double-charging
    headers = csrf_headers(client)
    res_pair = await asyncio.gather(
        client.post("/payments/create-order", json={"booking_id": booking_id, "payment_type": "advance"}, headers=headers),
        client.post("/payments/create-order", json={"booking_id": booking_id, "payment_type": "advance"}, headers=headers),
    )
    assert all(r.status_code == 201 for r in res_pair)
    order_ids = {r.json()["data"]["provider_order_id"] for r in res_pair}
    assert len(order_ids) == 1
    payment_id = uuid.UUID(res_pair[0].json()["data"]["payment_id"])

    # Simulate Razorpay stale pending order & reconcile via GET /v1/orders/{id}/payments
    pay_row = await db_session.get(Payment, payment_id)
    assert pay_row is not None
    pay_row.provider = "razorpay"
    pay_row.provider_order_id = "order_rzp_stale_101"
    pay_row.created_at = datetime.now(UTC) - timedelta(minutes=30)
    await db_session.commit()

    orig_key_id = settings.RAZORPAY_KEY_ID
    orig_key_sec = settings.RAZORPAY_KEY_SECRET
    orig_wh_sec = settings.RAZORPAY_WEBHOOK_SECRET
    settings.RAZORPAY_KEY_ID = "rzp_test_id"
    settings.RAZORPAY_KEY_SECRET = "rzp_test_sec"
    settings.RAZORPAY_WEBHOOK_SECRET = "rzp_wh_sec_123"
    try:
        # Mock capture forbidden in production
        with patch.object(settings, "ENVIRONMENT", "production"):
            prod_block = await client.post(f"/payments/{payment_id}/mock-capture", headers=csrf_headers(client))
            assert prod_block.status_code == 403

        # Admin triggers reconciliation -> captures stale order_rzp_stale_101
        await client.post(
            "/auth/login",
            json={"email": "admin@example.com", "password": "AdminPass@2026!"},
            headers=csrf_headers(client),
        )
        gw_resp = MagicMock(status_code=200)
        gw_resp.json.return_value = {
            "items": [
                {
                    "id": "pay_rzp_reconciled_01",
                    "order_id": "order_rzp_stale_101",
                    "amount": 300000,
                    "currency": "INR",
                    "status": "captured",
                }
            ]
        }

        class _FakeGetClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            get = AsyncMock(return_value=gw_resp)

        with patch("app.modules.payments.service.httpx", SimpleNamespace(AsyncClient=_FakeGetClient)):
            rec_res = await client.post(
                "/payments/admin/reconcile?older_than_minutes=15",
                headers=csrf_headers(client),
            )
        assert rec_res.status_code == 200
        assert rec_res.json()["data"]["reconciled_captured"] == 1

        # Duplicate Razorpay webhook replay succeeds idempotently without adding duplicate ledger rows
        wh_payload = json.dumps({
            "id": f"evt_rzp_{uuid.uuid4().hex[:8]}",
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_rzp_reconciled_01",
                        "order_id": "order_rzp_stale_101",
                        "amount": 300000,
                        "currency": "INR",
                    }
                }
            },
        })
        rzp_sig = hmac.new(
            settings.RAZORPAY_WEBHOOK_SECRET.encode("utf-8"),
            wh_payload.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        wh1 = await client.post(
            "/payments/webhooks/razorpay",
            content=wh_payload,
            headers={"X-Razorpay-Signature": rzp_sig, "Content-Type": "application/json"},
        )
        assert wh1.status_code == 200
        wh2 = await client.post(
            "/payments/webhooks/razorpay",
            content=wh_payload,
            headers={"X-Razorpay-Signature": rzp_sig, "Content-Type": "application/json"},
        )
        assert wh2.status_code == 200

        # Out-of-order delayed payment.failed NEVER overwrites an already-captured payment
        fail_wh_payload = json.dumps({
            "id": f"evt_rzp_fail_{uuid.uuid4().hex[:8]}",
            "event": "payment.failed",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_rzp_reconciled_01",
                        "order_id": "order_rzp_stale_101",
                        "amount": 300000,
                        "currency": "INR",
                    }
                }
            },
        })
        fail_sig = hmac.new(
            settings.RAZORPAY_WEBHOOK_SECRET.encode("utf-8"),
            fail_wh_payload.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        fail_wh = await client.post(
            "/payments/webhooks/razorpay",
            content=fail_wh_payload,
            headers={"X-Razorpay-Signature": fail_sig, "Content-Type": "application/json"},
        )
        assert fail_wh.status_code == 200
        post_fail_summary = await client.get(f"/payments/bookings/{booking_id}")
        assert post_fail_summary.json()["data"]["paid_amount_minor"] == 300000
        assert post_fail_summary.json()["data"]["payments"][0]["payment_status"] == "captured"

        # Customer cannot self-refund (BE-001 -> 403); Admin executes partial refund (100000) + over-refund guard (400)
        await client.post(
            "/auth/login",
            json={"email": "customer@example.com", "password": "CustomerPass@2026!"},
            headers=csrf_headers(client),
        )
        await client.post(
            f"/bookings/{booking_id}/cancel",
            json={"cancellation_reason": "Testing partial refund schedule"},
            headers=csrf_headers(client),
        )
        cust_forbidden = await client.post(
            f"/payments/{payment_id}/refund",
            json={"amount_minor": 100000, "reason": "Unauthorized customer refund"},
            headers=csrf_headers(client),
        )
        assert cust_forbidden.status_code == 403

        await client.post(
            "/auth/login",
            json={"email": "admin@example.com", "password": "AdminPass@2026!"},
            headers=csrf_headers(client),
        )
        with patch(
            "app.modules.payments.service.PaymentService._create_razorpay_refund",
            new=AsyncMock(return_value="rfnd_rzp_partial_01"),
        ):
            part_ref = await client.post(
                f"/payments/{payment_id}/refund",
                json={"amount_minor": 100000, "reason": "Partial cancellation refund"},
                headers=csrf_headers(client),
            )
            assert part_ref.status_code == 201
            over_ref = await client.post(
                f"/payments/{payment_id}/refund",
                json={"amount_minor": 250000, "reason": "Exceeds remaining refundable"},
                headers=csrf_headers(client),
            )
            assert over_ref.status_code == 400

        # refund.processed webhook completes remaining 200000 refund and marks payment refunded
        ref_wh_payload = json.dumps({
            "id": f"evt_rzp_ref_{uuid.uuid4().hex[:8]}",
            "event": "refund.processed",
            "payload": {
                "refund": {
                    "entity": {
                        "id": "rfnd_rzp_002",
                        "payment_id": "pay_rzp_reconciled_01",
                        "amount": 200000,
                        "notes": {"reason": "Remaining refund processed"},
                    }
                }
            },
        })
        ref_sig = hmac.new(
            settings.RAZORPAY_WEBHOOK_SECRET.encode("utf-8"),
            ref_wh_payload.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        ref_wh = await client.post(
            "/payments/webhooks/razorpay",
            content=ref_wh_payload,
            headers={"X-Razorpay-Signature": ref_sig, "Content-Type": "application/json"},
        )
        assert ref_wh.status_code == 200

        # Out-of-order delayed payment.captured NEVER reverts an already-refunded payment
        late_cap_payload = json.dumps({
            "id": f"evt_rzp_late_cap_{uuid.uuid4().hex[:8]}",
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_rzp_reconciled_01",
                        "order_id": "order_rzp_stale_101",
                        "amount": 300000,
                        "currency": "INR",
                    }
                }
            },
        })
        late_cap_sig = hmac.new(
            settings.RAZORPAY_WEBHOOK_SECRET.encode("utf-8"),
            late_cap_payload.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        late_cap = await client.post(
            "/payments/webhooks/razorpay",
            content=late_cap_payload,
            headers={"X-Razorpay-Signature": late_cap_sig, "Content-Type": "application/json"},
        )
        assert late_cap.status_code == 200

        await client.post(
            "/auth/login",
            json={"email": "admin@example.com", "password": "AdminPass@2026!"},
            headers=csrf_headers(client),
        )
        summary = await client.get(f"/payments/bookings/{booking_id}")
        assert summary.status_code == 200
        assert summary.json()["data"]["paid_amount_minor"] == 0
        assert summary.json()["data"]["payments"][0]["payment_status"] == "refunded"
        full_entries = summary.json()["data"]["ledger_entries"]
        net_comm = sum(
            e["amount_minor"] if e["direction"] == "debit" else -e["amount_minor"]
            for e in full_entries
            if e["entry_type"] == "platform_commission"
        )
        net_hold = sum(
            e["amount_minor"] if e["direction"] == "credit" else -e["amount_minor"]
            for e in full_entries
            if e["entry_type"] == "payout_hold"
        )
        assert net_comm == 0
        assert net_hold == 0
    finally:
        settings.RAZORPAY_KEY_ID = orig_key_id
        settings.RAZORPAY_KEY_SECRET = orig_key_sec
        settings.RAZORPAY_WEBHOOK_SECRET = orig_wh_sec


@pytest.mark.asyncio
async def test_metrics_endpoint_exposes_prometheus_histograms_and_sentry_hook(client: AsyncClient):
    from app.core.observability import scrub_sentry_event

    await client.get("http://testserver/health")
    res = await client.get("http://testserver/metrics")
    assert res.status_code == 200
    assert "maancamera_up 1" in res.text
    assert 'maancamera_http_requests_total{method="GET",path="/health",status="200"}' in res.text
    assert 'maancamera_http_request_duration_seconds_bucket{le="0.5"}' in res.text
    assert "maancamera_http_request_duration_seconds_count" in res.text

    raw_event = {
        "message": "Failure for customer@example.com phone +919876543210",
        "user": {"email": "customer@example.com", "ip_address": "1.2.3.4"},
        "request": {
            "cookies": {"mc_session": "secret-session-cookie"},
            "data": {"password": "SuperSecretPassword!"},
            "headers": {"Authorization": "Bearer secret", "User-Agent": "pytest"},
        },
        "exception": {
            "values": [
                {
                    "type": "RuntimeError",
                    "value": "Failed login customer@example.com +919876543210",
                    "stacktrace": {"frames": [{"filename": "app.py", "vars": {"secret": "123"}}]},
                }
            ]
        },
        "breadcrumbs": {"values": [{"message": "User +919876543210 clicked", "data": {"body": "x"}}]},
    }
    scrubbed = scrub_sentry_event(raw_event)
    assert "user" not in scrubbed
    assert "customer@example.com" not in scrubbed["message"]
    assert "9876543210" not in scrubbed["message"]
    assert "cookies" not in scrubbed["request"]
    assert "data" not in scrubbed["request"]
    assert scrubbed["request"]["headers"]["Authorization"] == "[REDACTED]"
    assert "vars" not in scrubbed["exception"]["values"][0]["stacktrace"]["frames"][0]
    assert "9876543210" not in scrubbed["exception"]["values"][0]["value"]


@pytest.mark.asyncio
async def test_headerless_webhook_payload_hash_fallback_and_celery_beat_and_search_availability(
    client: AsyncClient, db_session: AsyncSession, seed_users
):
    # 1. Celery beat schedules reconcile, quotation expiry, and expired auth cleanup tasks
    beat = celery_app.conf.beat_schedule
    assert "reconcile-stale-payments-15m" in beat
    assert "expire-stale-quotations-hourly" in beat
    assert "cleanup-expired-auth-daily" in beat

    # 2. Headerless + id-less webhook derives deterministic hash_{payload_hash} event idempotency key
    orig_wh = settings.RAZORPAY_WEBHOOK_SECRET
    settings.RAZORPAY_WEBHOOK_SECRET = "rzp_hash_fallback_secret"
    try:
        payload = json.dumps({"event": "order.paid", "payload": {"payment": {"entity": {"order_id": "missing_ord"}}}})
        sig = hmac.new(settings.RAZORPAY_WEBHOOK_SECRET.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
        r1 = await client.post("/payments/webhooks/razorpay", content=payload, headers={"X-Razorpay-Signature": sig})
        r2 = await client.post("/payments/webhooks/razorpay", content=payload, headers={"X-Razorpay-Signature": sig})
        assert r1.status_code == 200 and r2.status_code == 200
        expected_hash_id = f"hash_{hashlib.sha256(payload.encode('utf-8')).hexdigest()}"
        events = list((await db_session.execute(select(PaymentEvent).where(PaymentEvent.provider_event_id == expected_hash_id))).scalars().all())
        assert len(events) == 1
    finally:
        settings.RAZORPAY_WEBHOOK_SECRET = orig_wh

    # 3. Search q keyword + shoot_date availability excludes busy confirmed bookings
    prof = seed_users["professional_profile"]
    cust = seed_users["customer"]
    busy_date = date(2027, 1, 15)
    open_date = date(2027, 1, 16)
    db_session.add(
        Booking(
            customer_id=cust.id,
            professional_id=prof.id,
            shoot_date=busy_date,
            location="Pune",
            agreed_amount_minor=500000,
            booking_status="confirmed",
        )
    )
    await db_session.commit()

    q_res = await client.get(f"/search/professionals?q={prof.display_name.split()[0]}&shoot_date={open_date.isoformat()}")
    assert q_res.status_code == 200
    assert any(r["id"] == str(prof.id) for r in q_res.json()["data"]["results"])

    busy_res = await client.get(f"/search/professionals?q={prof.display_name.split()[0]}&shoot_date={busy_date.isoformat()}")
    assert busy_res.status_code == 200
    assert all(r["id"] != str(prof.id) for r in busy_res.json()["data"]["results"])

    # 4. S-3 guard rejects http://testserver origin when ENVIRONMENT != test
    with patch.object(settings, "ENVIRONMENT", "production"):
        blocked = await client.post(
            "/auth/logout",
            headers={"Origin": "http://testserver"},
        )
        assert blocked.status_code == 403
        assert blocked.json()["error"]["code"] == "CSRF_ORIGIN_MISMATCH"


@pytest.mark.asyncio
async def test_review_report_duplicate_and_threshold_under_review(
    client: AsyncClient, db_session: AsyncSession, seed_users
):
    from app.core.security import hash_password
    from app.modules.identity.models import User
    from app.modules.reviews.models import Review

    cust = seed_users["customer"]
    prof = seed_users["professional_profile"]
    bk = Booking(
        customer_id=cust.id,
        professional_id=prof.id,
        shoot_date=date(2026, 4, 1),
        location="Pune",
        agreed_amount_minor=100000,
        paid_amount_minor=100000,
        booking_status="completed",
        completion_status="customer_accepted",
    )
    db_session.add(bk)
    await db_session.flush()
    rev = Review(
        booking_id=bk.id,
        customer_id=cust.id,
        professional_id=prof.id,
        overall_rating=5.0,
        work_quality_rating=5.0,
        communication_rating=5.0,
        punctuality_rating=5.0,
        value_rating=5.0,
        review_text="Legitimate review protected against single-reporter brigade",
        moderation_status="approved",
    )
    db_session.add(rev)

    reporters = []
    for idx in range(3):
        u = User(
            email=f"reporter{idx}@example.com",
            password_hash=hash_password("RepPass@2026!"),
            full_name=f"Reporter {idx}",
            role="customer",
        )
        db_session.add(u)
        reporters.append(u)
    await db_session.commit()

    # Reporter 0 reports once (approved stays approved), duplicate attempt -> 409 Conflict
    await client.post("/auth/login", json={"email": "reporter0@example.com", "password": "RepPass@2026!"})
    r0 = await client.post(
        f"/reviews/{rev.id}/report",
        json={"reason": "spam"},
        headers=csrf_headers(client),
    )
    assert r0.status_code == 201
    r0_dup = await client.post(
        f"/reviews/{rev.id}/report",
        json={"reason": "spam"},
        headers=csrf_headers(client),
    )
    assert r0_dup.status_code == 409
    assert (await db_session.get(Review, rev.id)).moderation_status == "approved"

    # Reporter 1 -> still approved (< 3)
    await client.post(
        "/auth/login",
        json={"email": "reporter1@example.com", "password": "RepPass@2026!"},
        headers=csrf_headers(client),
    )
    assert (
        await client.post(f"/reviews/{rev.id}/report", json={"reason": "abuse"}, headers=csrf_headers(client))
    ).status_code == 201
    assert (await db_session.get(Review, rev.id)).moderation_status == "approved"

    # Reporter 2 -> threshold of 3 reached -> transitions to under_review
    await client.post(
        "/auth/login",
        json={"email": "reporter2@example.com", "password": "RepPass@2026!"},
        headers=csrf_headers(client),
    )
    assert (
        await client.post(f"/reviews/{rev.id}/report", json={"reason": "fake"}, headers=csrf_headers(client))
    ).status_code == 201
    await db_session.refresh(rev)
    assert rev.moderation_status == "under_review"
