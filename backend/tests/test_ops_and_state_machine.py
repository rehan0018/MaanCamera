"""Operational security (encrypted offsite backups, Alertmanager) and full workflow state-machine tests."""

import base64
import hashlib
import importlib.util
import os
import shutil
import subprocess
import uuid
from datetime import date, timedelta
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidTag
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.payments.service import compute_mock_signature
from tests.conftest import csrf_headers

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_offsite_backup_module():
    script_path = REPO_ROOT / "infra" / "scripts" / "offsite_backup.py"
    spec = importlib.util.spec_from_file_location("offsite_backup", script_path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def _login(client: AsyncClient, email: str, password: str) -> dict[str, str]:
    client.cookies.clear()
    res = await client.post("/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return csrf_headers(client)


def test_offsite_backup_encryption_and_fail_closed(tmp_path: Path, monkeypatch):
    mod = _load_offsite_backup_module()

    with pytest.raises(ValueError, match="BACKUP_ENCRYPTION_KEY is required"):
        mod.parse_backup_encryption_key("")

    with pytest.raises(ValueError, match="decode to exactly 32 bytes"):
        mod.parse_backup_encryption_key("too-short")

    hex_key_str = (b"\x11" * 32).hex()
    key = mod.parse_backup_encryption_key(hex_key_str)
    assert len(key) == 32
    b64_key_str = base64.urlsafe_b64encode(b"\x22" * 32).decode("ascii")
    assert mod.parse_backup_encryption_key(b64_key_str) == b"\x22" * 32

    plaintext = b"PGDMP-secret-customer-booking-row-and-phone-number-9876543210"
    aad = "postgres/dumps/maancamera_20261225.dump.gz.enc"
    encrypted = mod.encrypt_backup_bytes(plaintext, key, aad=aad)

    assert encrypted.startswith(b"MCENC1")
    assert plaintext not in encrypted
    assert mod.decrypt_backup_bytes(encrypted, key, aad=aad) == plaintext

    with pytest.raises(InvalidTag):
        mod.decrypt_backup_bytes(encrypted, key, aad="postgres/dumps/wrong-object.enc")

    wrong_key = b"\xff" * 32
    with pytest.raises(InvalidTag):
        mod.decrypt_backup_bytes(encrypted, wrong_key, aad=aad)

    # CLI decrypt roundtrip check
    enc_file = tmp_path / "dump.enc"
    out_file = tmp_path / "dump.out"
    enc_file.write_bytes(encrypted)
    monkeypatch.setenv("BACKUP_ENCRYPTION_KEY", hex_key_str)
    monkeypatch.setattr("sys.argv", ["offsite_backup.py", "decrypt", str(enc_file), str(out_file), aad])
    mod.main()
    assert hashlib.sha256(out_file.read_bytes()).hexdigest() == hashlib.sha256(plaintext).hexdigest()

    # Sync must fail closed when S3_BACKUP_BUCKET is configured without BACKUP_ENCRYPTION_KEY
    monkeypatch.setenv("S3_BACKUP_BUCKET", "mc-offsite-backups")
    monkeypatch.setenv("BACKUP_ENCRYPTION_KEY", "")
    with pytest.raises(ValueError, match="BACKUP_ENCRYPTION_KEY is required"):
        mod.run_offsite_sync()

    # Sync must fail closed in staging/production when S3_BACKUP_BUCKET is empty
    monkeypatch.setenv("S3_BACKUP_BUCKET", "")
    monkeypatch.setenv("ENVIRONMENT", "production")
    with pytest.raises(ValueError, match="S3_BACKUP_BUCKET is required"):
        mod.run_offsite_sync()

    # Development skips gracefully when S3_BACKUP_BUCKET is unset
    monkeypatch.setenv("ENVIRONMENT", "development")
    assert mod.run_offsite_sync()["status"] == "skipped"


def test_deploy_with_rollback_script_guards_and_auto_rollback(tmp_path: Path):
    script_path = REPO_ROOT / "infra" / "scripts" / "deploy_with_rollback.sh"
    src = script_path.read_text(encoding="utf-8")
    assert "Immutable commit IMAGE_TAG is required" in src
    assert "Rolling back services from" in src
    assert "wait_for_ready" in src

    bash_bin = shutil.which("bash")
    if os.name == "posix" and bash_bin:
        state_file = tmp_path / "active_tag"
        state_file.write_text("sha-prev-good\n", encoding="utf-8")
        calls_log = tmp_path / "compose_calls.log"
        stub_compose = tmp_path / "stub_compose.sh"
        stub_compose.write_text(
            f'#!/usr/bin/env bash\necho "${{IMAGE_TAG:-}}:$*" >> "{calls_log}"\n',
            encoding="utf-8",
        )
        stub_compose.chmod(0o755)
        stub_curl = tmp_path / "stub_curl.sh"
        stub_curl.write_text(
            "#!/usr/bin/env bash\nif [ \"${CURRENT_STATE:-bad}\" = \"good\" ]; then echo '{\"status\":\"ready\"}'; exit 0; fi\nexit 1\n",
            encoding="utf-8",
        )
        stub_curl.chmod(0o755)

        bad_tag_res = subprocess.run(
            [bash_bin, str(script_path), "latest"],
            capture_output=True,
            text=True,
        )
        assert bad_tag_res.returncode != 0

        env = {
            **os.environ,
            "STATE_FILE": str(state_file),
            "DOCKER_COMPOSE_BIN": str(stub_compose),
            "CURL_BIN": str(stub_curl),
            "RUN_PRE_BACKUP": "false",
            "HEALTH_RETRIES": "1",
            "HEALTH_INTERVAL_SEC": "0",
            "CURRENT_STATE": "bad",
        }
        rb_res = subprocess.run(
            [bash_bin, str(script_path), "sha-new-bad"],
            env=env,
            capture_output=True,
            text=True,
        )
        assert rb_res.returncode != 0
        assert state_file.read_text(encoding="utf-8").strip() == "sha-prev-good"
        logged = calls_log.read_text(encoding="utf-8")
        assert "sha-prev-good:-f docker-compose.prod.yml up -d --no-deps backend" in logged


def test_alertmanager_script_fail_closed_and_receivers(tmp_path: Path):
    script_path = REPO_ROOT / "infra" / "scripts" / "alertmanager-start.sh"
    template_path = REPO_ROOT / "infra" / "monitoring" / "alertmanager.yml"
    script_src = script_path.read_text(encoding="utf-8")

    # Never fall back to Alertmanager's own health endpoint
    assert "/-/healthy" not in template_path.read_text(encoding="utf-8")
    assert "ALERT_SLACK_WEBHOOK_URL" in script_src
    assert "ALERT_EMAIL_TO" in script_src
    assert "No Alertmanager notification receiver configured" in script_src

    sh_bin = shutil.which("sh")
    if os.name == "posix" and sh_bin:
        empty_out = tmp_path / "am-empty.yml"
        base_env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "ALERTMANAGER_RENDER_ONLY_PATH": str(empty_out),
            "ALERTMANAGER_TEMPLATE": str(template_path),
        }
        empty_run = subprocess.run(
            [sh_bin, str(script_path)],
            env=base_env,
            capture_output=True,
            text=True,
        )
        assert empty_run.returncode != 0
        assert not empty_out.exists()

        valid_out = tmp_path / "am-valid.yml"
        valid_env = {
            **base_env,
            "ALERTMANAGER_RENDER_ONLY_PATH": str(valid_out),
            "ALERT_SLACK_WEBHOOK_URL": "https://alerts.example.invalid/slack-ci-dummy",
            "ALERT_SLACK_CHANNEL": "#maancamera-ops",
            "ALERT_EMAIL_TO": "oncall@maancamera.in",
            "SMTP_HOST": "smtp.example.com",
            "SMTP_PORT": "587",
        }
        valid_run = subprocess.run(
            [sh_bin, str(script_path)],
            env=valid_env,
            capture_output=True,
            text=True,
        )
        assert valid_run.returncode == 0, valid_run.stderr
        rendered = valid_out.read_text(encoding="utf-8")
        assert "slack_configs:" in rendered
        assert "email_configs:" in rendered
        assert "smtp.example.com:587" in rendered
        assert "oncall@maancamera.in" in rendered


@pytest.mark.asyncio
async def test_radius_search_blocked_calendar_and_quote_conflict(
    client: AsyncClient, db_session: AsyncSession, seed_users
):
    prof = seed_users["professional_profile"]
    prof.latitude = 18.5204
    prof.longitude = 73.8567
    prof.service_radius_km = 40
    await db_session.commit()

    # Pimpri (~13 km from Pune) succeeds and reports distance_km
    near_res = await client.get(
        "/search/professionals",
        params={"latitude": 18.6298, "longitude": 73.7997, "radius_km": 30},
    )
    assert near_res.status_code == 200, near_res.text
    near_items = near_res.json()["data"]["results"]
    assert len(near_items) == 1
    assert near_items[0]["id"] == str(prof.id)
    assert near_items[0]["distance_km"] is not None
    assert 5.0 <= near_items[0]["distance_km"] <= 20.0

    # Mumbai (~118 km from Pune) within 30 km excludes the Pune studio
    far_res = await client.get(
        "/search/professionals",
        params={"latitude": 19.0760, "longitude": 72.8777, "radius_km": 30},
    )
    assert far_res.status_code == 200
    assert far_res.json()["data"]["total_results"] == 0

    # Professional blocks an explicit unavailable date on studio calendar
    pro_headers = await _login(client, "pro@example.com", "ProPass@2026!")
    blocked_day = date.today() + timedelta(days=45)
    block_res = await client.post(
        "/professionals/me/availability",
        json={"blocked_date": blocked_day.isoformat(), "reason": "Destination travel hold"},
        headers=pro_headers,
    )
    assert block_res.status_code == 201, block_res.text
    block_id = block_res.json()["data"]["id"]

    dup_res = await client.post(
        "/professionals/me/availability",
        json={"blocked_date": blocked_day.isoformat(), "reason": "Duplicate"},
        headers=pro_headers,
    )
    assert dup_res.status_code == 409

    # Public availability reflects the blocked date and search excludes that shoot_date
    pub_avail = await client.get(f"/professionals/{prof.id}/availability")
    assert pub_avail.status_code == 200
    assert blocked_day.isoformat() in pub_avail.json()["data"]["unavailable_dates"]

    avail_search = await client.get(
        "/search/professionals",
        params={"shoot_date": blocked_day.isoformat()},
    )
    assert avail_search.status_code == 200
    assert avail_search.json()["data"]["total_results"] == 0

    # Customer sends enquiry on blocked_day, pro quotes, customer acceptance fails with 409 Conflict
    cust_headers = await _login(client, "customer@example.com", "CustomerPass@2026!")
    enq_res = await client.post(
        "/enquiries",
        json={
            "category_id": str(seed_users["category"].id),
            "title": "Blocked Date Wedding Check",
            "description": "Testing calendar conflict during quotation acceptance.",
            "shoot_date": blocked_day.isoformat(),
            "location": "Kothrud, Pune",
            "city": "Pune",
            "professional_ids": [str(prof.id)],
        },
        headers=cust_headers,
    )
    assert enq_res.status_code == 201, enq_res.text
    enquiry_id = enq_res.json()["data"]["id"]

    pro_headers = await _login(client, "pro@example.com", "ProPass@2026!")
    quote_res = await client.post(
        "/quotations",
        json={
            "enquiry_id": enquiry_id,
            "total_amount_minor": 600000,
            "advance_amount_minor": 200000,
            "scope_of_work": "Two-photographer candid + film team.",
        },
        headers=pro_headers,
    )
    assert quote_res.status_code == 201, quote_res.text
    quote_id = quote_res.json()["data"]["id"]

    cust_headers = await _login(client, "customer@example.com", "CustomerPass@2026!")
    blocked_accept = await client.post(f"/quotations/{quote_id}/accept", headers=cust_headers)
    assert blocked_accept.status_code == 409

    # Unblocking allows acceptance and creates the booking cleanly
    pro_headers = await _login(client, "pro@example.com", "ProPass@2026!")
    unblock_res = await client.delete(
        f"/professionals/me/availability/{block_id}", headers=pro_headers
    )
    assert unblock_res.status_code == 200

    cust_headers = await _login(client, "customer@example.com", "CustomerPass@2026!")
    ok_accept = await client.post(f"/quotations/{quote_id}/accept", headers=cust_headers)
    assert ok_accept.status_code == 200, ok_accept.text


@pytest.mark.asyncio
async def test_delivery_payout_release_invoice_and_partial_refund_commission(
    client: AsyncClient, seed_users
):
    prof = seed_users["professional_profile"]
    shoot_day = date.today() + timedelta(days=20)

    cust_headers = await _login(client, "customer@example.com", "CustomerPass@2026!")
    enq_res = await client.post(
        "/enquiries",
        json={
            "category_id": str(seed_users["category"].id),
            "title": "Invoice & Payout Test Event",
            "description": "Need complete coverage and edited album deliverables.",
            "shoot_date": shoot_day.isoformat(),
            "location": "Baner, Pune",
            "city": "Pune",
            "professional_ids": [str(prof.id)],
        },
        headers=cust_headers,
    )
    assert enq_res.status_code == 201
    enquiry_id = enq_res.json()["data"]["id"]

    pro_headers = await _login(client, "pro@example.com", "ProPass@2026!")
    quote_res = await client.post(
        "/quotations",
        json={
            "enquiry_id": enquiry_id,
            "total_amount_minor": 100000,
            "advance_amount_minor": 20000,
            "scope_of_work": "Full day event photos and deliverables.",
        },
        headers=pro_headers,
    )
    assert quote_res.status_code == 201
    quote_id = quote_res.json()["data"]["id"]

    cust_headers = await _login(client, "customer@example.com", "CustomerPass@2026!")
    accept_res = await client.post(f"/quotations/{quote_id}/accept", headers=cust_headers)
    assert accept_res.status_code == 200
    booking_id = accept_res.json()["data"]["booking"]["id"]

    # Pay advance (20,000) -> booking moves to confirmed
    adv_ord = await client.post(
        "/payments/create-order",
        json={"booking_id": booking_id, "payment_type": "advance"},
        headers=cust_headers,
    )
    assert adv_ord.status_code == 201
    adv_data = adv_ord.json()["data"]
    adv_pay_id = adv_data["payment_id"]
    adv_gw_id = f"pay_adv_{uuid.uuid4().hex[:10]}"
    adv_ver = await client.post(
        "/payments/verify",
        json={
            "payment_id": adv_pay_id,
            "provider_payment_id": adv_gw_id,
            "provider_signature": compute_mock_signature(adv_data["provider_order_id"], adv_gw_id),
            "amount_minor": 20000,
        },
        headers=cust_headers,
    )
    assert adv_ver.status_code == 200, adv_ver.text

    # Professional marks booking delivered
    pro_headers = await _login(client, "pro@example.com", "ProPass@2026!")
    deliver_res = await client.post(f"/bookings/{booking_id}/deliver", headers=pro_headers)
    assert deliver_res.status_code == 200
    assert deliver_res.json()["data"]["completion_status"] == "delivered"

    # Customer cannot complete before paying remaining balance
    cust_headers = await _login(client, "customer@example.com", "CustomerPass@2026!")
    early_complete = await client.post(f"/bookings/{booking_id}/complete", headers=cust_headers)
    assert early_complete.status_code == 400

    # Pay balance (80,000), then complete
    bal_ord = await client.post(
        "/payments/create-order",
        json={"booking_id": booking_id, "payment_type": "balance"},
        headers=cust_headers,
    )
    assert bal_ord.status_code == 201
    bal_data = bal_ord.json()["data"]
    bal_pay_id = bal_data["payment_id"]
    bal_gw_id = f"pay_bal_{uuid.uuid4().hex[:10]}"
    bal_ver = await client.post(
        "/payments/verify",
        json={
            "payment_id": bal_pay_id,
            "provider_payment_id": bal_gw_id,
            "provider_signature": compute_mock_signature(bal_data["provider_order_id"], bal_gw_id),
            "amount_minor": 80000,
        },
        headers=cust_headers,
    )
    assert bal_ver.status_code == 200

    complete_res = await client.post(f"/bookings/{booking_id}/complete", headers=cust_headers)
    assert complete_res.status_code == 200
    assert complete_res.json()["data"]["booking_status"] == "completed"
    assert complete_res.json()["data"]["completion_status"] == "customer_accepted"

    # Customer cannot release payout; admin can release once; double release fails
    forbidden_payout = await client.post(
        f"/payments/bookings/{booking_id}/release-payout",
        json={"reference_id": "UTR-CUST-001"},
        headers=cust_headers,
    )
    assert forbidden_payout.status_code == 403

    admin_headers = await _login(client, "admin@example.com", "AdminPass@2026!")
    payout_res = await client.post(
        f"/payments/bookings/{booking_id}/release-payout",
        json={"reference_id": "UTR-ADMIN-9001", "notes": "Settled to studio bank"},
        headers=admin_headers,
    )
    assert payout_res.status_code == 200, payout_res.text
    payout_data = payout_res.json()["data"]
    # 10% default commission -> 10,000 commission, 90,000 payout released
    assert payout_data["released_amount_minor"] == 90000
    assert payout_data["ledger_summary"]["payout_hold_minor"] == 0
    assert payout_data["ledger_summary"]["payout_released_minor"] == 90000

    second_payout = await client.post(
        f"/payments/bookings/{booking_id}/release-payout",
        json={"reference_id": "UTR-ADMIN-9002"},
        headers=admin_headers,
    )
    assert second_payout.status_code == 400

    # Invoice on completed & payout-released booking reflects GST breakdown
    cust_headers = await _login(client, "customer@example.com", "CustomerPass@2026!")
    inv_res = await client.get(f"/payments/bookings/{booking_id}/invoice")
    assert inv_res.status_code == 200, inv_res.text
    inv = inv_res.json()["data"]
    assert inv["gross_captured_minor"] == 100000
    assert inv["total_refunded_minor"] == 0
    assert inv["net_collected_minor"] == 100000
    assert inv["platform_commission_minor"] == 10000
    assert inv["payout_released_minor"] == 90000
    assert inv["payout_hold_minor"] == 0
    assert inv["cgst_minor"] + inv["sgst_minor"] == inv["gst_total_minor"]
    assert inv["commission_taxable_minor"] + inv["gst_total_minor"] == inv["platform_commission_minor"]

    # Split partial refunds (10,003 + 9,997 = 20,000) verify cumulative commission reversal rounding
    enq2 = await client.post(
        "/enquiries",
        json={
            "category_id": str(seed_users["category"].id),
            "title": "Split Refund Booking Check",
            "description": "Verify cumulative commission reversal across split refunds.",
            "shoot_date": (shoot_day + timedelta(days=5)).isoformat(),
            "location": "Baner, Pune",
            "city": "Pune",
            "professional_ids": [str(prof.id)],
        },
        headers=cust_headers,
    )
    assert enq2.status_code == 201
    pro_headers = await _login(client, "pro@example.com", "ProPass@2026!")
    q2 = await client.post(
        "/quotations",
        json={
            "enquiry_id": enq2.json()["data"]["id"],
            "total_amount_minor": 100000,
            "advance_amount_minor": 20000,
            "scope_of_work": "Studio shoot advance refundable check.",
        },
        headers=pro_headers,
    )
    assert q2.status_code == 201
    cust_headers = await _login(client, "customer@example.com", "CustomerPass@2026!")
    a2 = await client.post(f"/quotations/{q2.json()['data']['id']}/accept", headers=cust_headers)
    assert a2.status_code == 200
    b2_id = a2.json()["data"]["booking"]["id"]

    ord2 = await client.post(
        "/payments/create-order",
        json={"booking_id": b2_id, "payment_type": "advance"},
        headers=cust_headers,
    )
    assert ord2.status_code == 201
    ord2_data = ord2.json()["data"]
    p2_id = ord2_data["payment_id"]
    p2_gw_id = f"pay_split_{uuid.uuid4().hex[:10]}"
    ver2 = await client.post(
        "/payments/verify",
        json={
            "payment_id": p2_id,
            "provider_payment_id": p2_gw_id,
            "provider_signature": compute_mock_signature(ord2_data["provider_order_id"], p2_gw_id),
            "amount_minor": 20000,
        },
        headers=cust_headers,
    )
    assert ver2.status_code == 200

    admin_headers = await _login(client, "admin@example.com", "AdminPass@2026!")
    r1 = await client.post(
        f"/payments/{p2_id}/refund",
        json={"amount_minor": 10003, "reason": "First split refund for travel fee"},
        headers=admin_headers,
    )
    assert r1.status_code == 201, r1.text
    r2 = await client.post(
        f"/payments/{p2_id}/refund",
        json={"amount_minor": 9997, "reason": "Second split refund remainder"},
        headers=admin_headers,
    )
    assert r2.status_code == 201, r2.text

    inv2 = (await client.get(f"/payments/bookings/{b2_id}/invoice")).json()["data"]
    assert inv2["gross_captured_minor"] == 20000
    assert inv2["total_refunded_minor"] == 20000
    assert inv2["net_collected_minor"] == 0
    assert inv2["commission_reversed_minor"] == 2000
    assert inv2["platform_commission_minor"] == 0
    assert inv2["payout_hold_minor"] == 0


@pytest.mark.asyncio
async def test_messaging_isolation_and_admin_console_user_suspension(
    client: AsyncClient, db_session: AsyncSession, seed_users
):
    prof = seed_users["professional_profile"]
    # Register a second unrelated customer (bystander)
    await client.post(
        "/auth/register",
        json={
            "full_name": "Bystander Customer",
            "email": "bystander@example.com",
            "password": "StrongPass@2026!",
            "role": "customer",
        },
    )

    cust_headers = await _login(client, "customer@example.com", "CustomerPass@2026!")
    enq_res = await client.post(
        "/enquiries",
        json={
            "category_id": str(seed_users["category"].id),
            "title": "Messaging Thread Shoot",
            "description": "Discuss schedule and shot list before booking.",
            "location": "Pune",
            "city": "Pune",
            "professional_ids": [str(prof.id)],
        },
        headers=cust_headers,
    )
    assert enq_res.status_code == 201
    enquiry_id = enq_res.json()["data"]["id"]

    # Customer starts a conversation; calling again reuses the same thread
    conv_res = await client.post(
        "/conversations",
        json={"enquiry_id": enquiry_id, "professional_id": str(prof.id)},
        headers=cust_headers,
    )
    assert conv_res.status_code == 201, conv_res.text
    conv_id = conv_res.json()["data"]["id"]

    conv_dup = await client.post(
        "/conversations",
        json={"enquiry_id": enquiry_id, "professional_id": str(prof.id)},
        headers=cust_headers,
    )
    assert conv_dup.status_code == 201
    assert conv_dup.json()["data"]["id"] == conv_id

    # Non-admin cannot inject system message
    sys_msg_try = await client.post(
        f"/conversations/{conv_id}/messages",
        json={"message_type": "system", "content": "Spoofed system notice"},
        headers=cust_headers,
    )
    assert sys_msg_try.status_code == 403

    msg_res = await client.post(
        f"/conversations/{conv_id}/messages",
        json={"message_type": "text", "content": "Can we start at 7 AM?"},
        headers=cust_headers,
    )
    assert msg_res.status_code == 201

    # Professional sees unread_count == 1, reading messages clears it
    await _login(client, "pro@example.com", "ProPass@2026!")
    pro_convs = await client.get("/conversations")
    assert pro_convs.status_code == 200
    assert pro_convs.json()["data"][0]["id"] == conv_id
    assert pro_convs.json()["data"][0]["unread_count"] == 1

    msgs_get = await client.get(f"/conversations/{conv_id}/messages")
    assert msgs_get.status_code == 200
    assert msgs_get.json()["data"][0]["content"] == "Can we start at 7 AM?"

    pro_convs_after = await client.get("/conversations")
    assert pro_convs_after.json()["data"][0]["unread_count"] == 0

    # Bystander cannot open or access conversation or messages (403 app check / 404 under Postgres RLS)
    by_headers = await _login(client, "bystander@example.com", "StrongPass@2026!")
    assert (
        await client.post(
            "/conversations",
            json={"enquiry_id": enquiry_id, "professional_id": str(prof.id)},
            headers=by_headers,
        )
    ).status_code in (403, 404)
    assert (await client.get(f"/conversations/{conv_id}/messages")).status_code in (403, 404)
    assert (
        await client.post(
            f"/conversations/{conv_id}/messages",
            json={"message_type": "text", "content": "Unauthorized"},
            headers=by_headers,
        )
    ).status_code in (403, 404)

    # Admin console endpoints: disputes, bookings, users, and immediate session revocation on suspend
    admin_headers = await _login(client, "admin@example.com", "AdminPass@2026!")
    disputes_res = await client.get("/admin/disputes")
    bookings_res = await client.get("/admin/bookings")
    users_res = await client.get("/admin/users", params={"role_filter": "customer"})
    assert disputes_res.status_code == 200
    assert bookings_res.status_code == 200
    assert users_res.status_code == 200
    bystander_row = next(
        u for u in users_res.json()["data"] if u["email"] == "bystander@example.com"
    )

    suspend_res = await client.patch(
        f"/admin/users/{bystander_row['id']}/status",
        json={"status": "suspended", "reason": "Spam reports confirmed"},
        headers=admin_headers,
    )
    assert suspend_res.status_code == 200
    assert suspend_res.json()["data"]["status"] == "suspended"

    # Bystander login now fails while suspended
    client.cookies.clear()
    login_blocked = await client.post(
        "/auth/login",
        json={"email": "bystander@example.com", "password": "StrongPass@2026!"},
    )
    assert login_blocked.status_code in (401, 403)

    # Admin reactivates user -> login works again
    admin_headers = await _login(client, "admin@example.com", "AdminPass@2026!")
    reactivate_res = await client.patch(
        f"/admin/users/{bystander_row['id']}/status",
        json={"status": "active", "reason": "Appeal approved"},
        headers=admin_headers,
    )
    assert reactivate_res.status_code == 200
    client.cookies.clear()
    login_ok = await client.post(
        "/auth/login",
        json={"email": "bystander@example.com", "password": "StrongPass@2026!"},
    )
    assert login_ok.status_code == 200


@pytest.mark.asyncio
async def test_sms_provider_transports_and_production_config_guards(monkeypatch):
    from pydantic import ValidationError

    from app.core.config import Settings, settings
    from app.integrations.notifications import mailer

    sent_calls: list[tuple[str, dict]] = []

    class _MockResp:
        status_code = 200

    class _MockAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url: str, **kwargs):
            sent_calls.append((url, kwargs))
            return _MockResp()

    monkeypatch.setattr(mailer.httpx, "AsyncClient", _MockAsyncClient)

    # 1. Twilio adapter
    monkeypatch.setattr(settings, "SMS_PROVIDER", "twilio")
    monkeypatch.setattr(settings, "TWILIO_ACCOUNT_SID", "AC_TEST_123")
    monkeypatch.setattr(settings, "TWILIO_AUTH_TOKEN", "tok_test_123")
    monkeypatch.setattr(settings, "TWILIO_FROM_NUMBER", "+15005550006")
    assert await mailer.dispatch_sms_via_provider("+919876543210", "123456", "phone_verification") is True
    assert "Accounts/AC_TEST_123/Messages.json" in sent_calls[-1][0]

    # 2. MSG91 adapter
    monkeypatch.setattr(settings, "SMS_PROVIDER", "msg91")
    monkeypatch.setattr(settings, "MSG91_AUTH_KEY", "msg91_key")
    monkeypatch.setattr(settings, "MSG91_TEMPLATE_ID", "tmpl_123")
    assert await mailer.dispatch_sms_via_provider("+919876543210", "654321", "phone_verification") is True
    assert "control.msg91.com/api/v5/flow/" in sent_calls[-1][0]

    # 3. Webhook adapter
    monkeypatch.setattr(settings, "SMS_PROVIDER", "webhook")
    monkeypatch.setattr(settings, "SMS_WEBHOOK_URL", "https://sms.example.invalid/send")
    monkeypatch.setattr(settings, "SMS_WEBHOOK_TOKEN", "wh_bearer")
    assert await mailer.dispatch_sms_via_provider("+919876543210", "112233", "phone_verification") is True
    assert sent_calls[-1][0] == "https://sms.example.invalid/send"

    # 4. Production fail-closed validation for SMS & RazorpayX
    prod_base = {
        "ENVIRONMENT": "production",
        "DEBUG": False,
        "SECRET_KEY": "a" * 36,
        "CSRF_SECRET": "b" * 36,
        "DATABASE_URL": "postgresql+asyncpg://prod:strong_pass@postgres:5432/mc",
        "SYNC_DATABASE_URL": "postgresql://prod:strong_pass@postgres:5432/mc",
        "S3_SECRET_ACCESS_KEY": "strong_prod_s3_secret",
        "S3_PUBLIC_ENDPOINT_URL": "https://media.example.com",
        "FRONTEND_URL": "https://example.com",
        "CORS_ORIGINS": ["https://example.com"],
        "PAYMENT_PROVIDER": "bank_transfer",
    }
    with pytest.raises(ValidationError, match="Twilio SMS credentials"):
        Settings(**prod_base, SMS_PROVIDER="twilio")
    with pytest.raises(ValidationError, match="SMS_WEBHOOK_URL must be an https://"):
        Settings(**prod_base, SMS_PROVIDER="webhook", SMS_WEBHOOK_URL="http://insecure.local/sms")
    with pytest.raises(ValidationError, match="RazorpayX credentials"):
        Settings(**prod_base, PAYOUT_PROVIDER="razorpayx")


@pytest.mark.asyncio
async def test_smtp_email_delivery_transport(monkeypatch):
    from app.core.config import settings
    from app.integrations.notifications import mailer

    sent_messages: list[object] = []

    class _MockSMTP:
        def __init__(self, host: str, port: int, timeout: int = 10):
            self.host = host
            self.port = port

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def starttls(self):
            pass

        def login(self, user: str, password: str):
            pass

        def send_message(self, msg):
            sent_messages.append(msg)

    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.example.invalid")
    monkeypatch.setattr(settings, "SMTP_PORT", 587)
    monkeypatch.setattr(settings, "SMTP_USE_TLS", True)
    monkeypatch.setattr(settings, "SMTP_USER", "mailer")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "secret")
    monkeypatch.setattr(mailer.smtplib, "SMTP", _MockSMTP)

    await mailer.send_email_notification(
        "customer@example.com",
        "Verification Link",
        "Open verify link",
        "email_verification",
    )
    assert len(sent_messages) == 1
    assert sent_messages[0]["To"] == "customer@example.com"
    assert sent_messages[0]["Subject"] == "Verification Link"


@pytest.mark.asyncio
async def test_razorpayx_payout_release_integration(
    client: AsyncClient, db_session: AsyncSession, seed_users, monkeypatch
):
    from app.core.config import settings
    from app.modules.payments import service as payment_service_mod

    prof = seed_users["professional_profile"]
    cust_headers = await _login(client, "customer@example.com", "CustomerPass@2026!")
    shoot_day = date.today() + timedelta(days=45)

    enq = await client.post(
        "/enquiries",
        json={
            "category_id": str(seed_users["category"].id),
            "title": "RazorpayX Payout Integration Shoot",
            "description": "Verify gateway payout API invocation on completion.",
            "shoot_date": shoot_day.isoformat(),
            "location": "Koregaon Park, Pune",
            "city": "Pune",
            "professional_ids": [str(prof.id)],
        },
        headers=cust_headers,
    )
    assert enq.status_code == 201
    pro_headers = await _login(client, "pro@example.com", "ProPass@2026!")
    q_res = await client.post(
        "/quotations",
        json={
            "enquiry_id": enq.json()["data"]["id"],
            "total_amount_minor": 50000,
            "advance_amount_minor": 50000,
            "scope_of_work": "Full shoot with instant RazorpayX settlement check.",
        },
        headers=pro_headers,
    )
    assert q_res.status_code == 201

    cust_headers = await _login(client, "customer@example.com", "CustomerPass@2026!")
    acc = await client.post(f"/quotations/{q_res.json()['data']['id']}/accept", headers=cust_headers)
    assert acc.status_code == 200
    booking_id = acc.json()["data"]["booking"]["id"]

    ord_res = await client.post(
        "/payments/create-order",
        json={"booking_id": booking_id, "payment_type": "advance"},
        headers=cust_headers,
    )
    assert ord_res.status_code == 201
    ord_data = ord_res.json()["data"]
    gw_pay_id = f"pay_rx_{uuid.uuid4().hex[:10]}"
    ver_res = await client.post(
        "/payments/verify",
        json={
            "payment_id": ord_data["payment_id"],
            "provider_payment_id": gw_pay_id,
            "provider_signature": compute_mock_signature(ord_data["provider_order_id"], gw_pay_id),
            "amount_minor": 50000,
        },
        headers=cust_headers,
    )
    assert ver_res.status_code == 200
    comp = await client.post(f"/bookings/{booking_id}/complete", headers=cust_headers)
    assert comp.status_code == 200

    class _MockRzpResponse:
        status_code = 200

        @staticmethod
        def json():
            return {"id": "pout_rx_test_001"}

    class _MockRzpClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url: str, **kwargs):
            assert url == "https://api.razorpay.com/v1/payouts"
            assert kwargs["json"]["fund_account_id"] == "fa_test_pro_99"
            assert kwargs["json"]["amount"] == 45000
            return _MockRzpResponse()

    monkeypatch.setattr(settings, "PAYOUT_PROVIDER", "razorpayx")
    monkeypatch.setattr(settings, "RAZORPAY_KEY_ID", "rzp_test_key")
    monkeypatch.setattr(settings, "RAZORPAY_KEY_SECRET", "rzp_test_sec")
    monkeypatch.setattr(settings, "RAZORPAYX_ACCOUNT_NUMBER", "2323230001234567")
    monkeypatch.setattr(payment_service_mod.httpx, "AsyncClient", _MockRzpClient)

    admin_headers = await _login(client, "admin@example.com", "AdminPass@2026!")
    missing_fa = await client.post(
        f"/payments/bookings/{booking_id}/release-payout",
        json={"reference_id": "UTR-RX-MISSING-FA"},
        headers=admin_headers,
    )
    assert missing_fa.status_code == 400

    rel = await client.post(
        f"/payments/bookings/{booking_id}/release-payout",
        json={
            "reference_id": "UTR-RX-0001",
            "fund_account_id": "fa_test_pro_99",
            "payout_mode": "IMPS",
        },
        headers=admin_headers,
    )
    assert rel.status_code == 200, rel.text
    assert rel.json()["data"]["gateway_payout_id"] == "pout_rx_test_001"
    assert rel.json()["data"]["ledger_summary"]["payout_released_minor"] == 45000
