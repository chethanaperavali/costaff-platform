from __future__ import annotations

import base64
import csv
import io
import sys
import unittest
import zlib
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import BackgroundTasks, HTTPException
from openpyxl import load_workbook

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import app.main as main_mod  # noqa: E402


def run_sync_coro(coro):
    try:
        coro.send(None)
    except StopIteration as stop:
        return stop.value
    raise RuntimeError("Coroutine yielded unexpectedly")


def extract_pdf_text_bytes(pdf_bytes: bytes) -> bytes:
    """Decode ASCII85 + FlateDecode streams inside a ReportLab PDF for text assertions."""
    chunks = [pdf_bytes]
    start = 0
    while True:
        idx = pdf_bytes.find(b"stream", start)
        if idx == -1:
            break
        end = pdf_bytes.find(b"endstream", idx)
        if end == -1:
            break
        raw = pdf_bytes[idx + 6 : end].strip(b"\r\n")
        try:
            decoded = base64.a85decode(raw, adobe=True) if raw.endswith(b"~>") else raw
            chunks.append(zlib.decompress(decoded))
        except Exception:
            pass
        start = end + 9
    return b"\n".join(chunks)


class FakeResponse:
    def __init__(self, data):
        self.data = data


class FakeQuery:
    def __init__(self, db_store: FakeSupabase, table_name: str):
        self.db_store = db_store
        self.table_name = table_name
        self._filters: list[tuple[str, object]] = []
        self._limit: int | None = None
        self._order: tuple[str, bool] | None = None
        self._single = False
        self._op = "select"
        self._payload = None

    def select(self, *_args, **_kwargs):
        self._op = "select"
        return self

    def insert(self, payload):
        self._op = "insert"
        self._payload = payload
        return self

    def update(self, payload):
        self._op = "update"
        self._payload = payload
        return self

    def upsert(self, payload):
        self._op = "upsert"
        self._payload = payload
        return self

    def eq(self, col, val):
        self._filters.append((col, val))
        return self

    def order(self, col, desc=False):
        self._order = (col, desc)
        return self

    def limit(self, n):
        self._limit = n
        return self

    def single(self):
        self._single = True
        return self

    def _matches(self, row):
        return all(row.get(k) == v for k, v in self._filters)

    def _sync_views_from_user_profiles(self, up_row):
        prof = {
            "id": up_row["user_id"],
            "email": up_row["email"],
            "full_name": up_row["full_name"],
            "role": up_row["role"],
            "department": up_row.get("department"),
            "supervisor_id": up_row.get("superior_id"),
            "manager_id": up_row.get("manager_id"),
            "is_active": up_row.get("account_status", "active") == "active",
            "created_at": up_row.get("created_at", "2026-12-07T00:00:00Z"),
        }
        existing = next((p for p in self.db_store.tables["profiles"] if p["id"] == prof["id"]), None)
        if existing:
            existing.update(prof)
        else:
            self.db_store.tables["profiles"].append(prof)

    def execute(self):
        table = self.db_store.tables[self.table_name]
        if self._op == "select":
            rows = [dict(r) for r in table if self._matches(r)]
            if self._order:
                col, desc = self._order
                rows.sort(key=lambda r: r.get(col) or "", reverse=desc)
            if self._limit is not None:
                rows = rows[: self._limit]
            if self._single:
                return FakeResponse(rows[0] if rows else None)
            return FakeResponse(rows)
        if self._op == "insert":
            item = dict(self._payload)
            if self.table_name == "expenses":
                item.setdefault("id", f"exp-{len(table)+1:04d}-1111-2222-3333-444455556666")
                item.setdefault("created_at", "2026-12-07T00:00:00Z")
                item.setdefault("refunded_amount", 0)
                item.setdefault("approved_amount", None)
                item.setdefault("payment_status", "not_paid")
                emp = next((p for p in self.db_store.tables["profiles"] if p["id"] == item["employee_id"]), None)
                if emp:
                    item.setdefault("employee_name", emp["full_name"])
            elif self.table_name == "expense_documents":
                item.setdefault("id", f"doc-{len(table)+1}")
            elif self.table_name == "notifications":
                item.setdefault("notification_id", f"notif-{len(table)+1}")
                item.setdefault("is_read", False)
            elif self.table_name == "user_profiles":
                self._sync_views_from_user_profiles(item)
            table.append(item)
            return FakeResponse([dict(item)])
        if self._op == "update":
            updated = []
            for r in table:
                if self._matches(r):
                    r.update(self._payload)
                    if self.table_name == "user_profiles":
                        self._sync_views_from_user_profiles(r)
                    updated.append(dict(r))
            return FakeResponse(updated)
        if self._op == "upsert":
            item = dict(self._payload)
            if self.table_name == "supervisor_limits":
                existing = next((r for r in table if r["supervisor_id"] == item["supervisor_id"]), None)
                if existing:
                    existing.update(item)
                    return FakeResponse([dict(existing)])
            table.append(item)
            return FakeResponse([dict(item)])
        return FakeResponse([])


class FakeStorageBucket:
    def __init__(self, store, bucket_name):
        self.store = store
        self.bucket_name = bucket_name

    def upload(self, path, content, file_options=None):
        self.store.files[(self.bucket_name, path)] = content
        return {"Key": path}

    def create_signed_url(self, path, expires_in):
        return {"signedURL": f"https://example.supabase.co/storage/v1/object/sign/{self.bucket_name}/{path}?token=abc"}


class FakeStorage:
    def __init__(self, store):
        self.store = store

    def from_(self, bucket_name):
        return FakeStorageBucket(self.store, bucket_name)


class FakeAuthAdmin:
    def __init__(self, store):
        self.store = store
        self.calls: list[dict] = []

    def generate_link(self, params):
        self.calls.append(params)
        email = params["email"]
        existing = next((p for p in self.store.tables["profiles"] if p["email"] == email), None)
        uid = existing["id"] if existing else f"user-{len(self.store.tables['profiles'])+1}"
        return {
            "user": {"id": uid, "email": email},
            "properties": {"action_link": f"https://auth.example.com/verify?type={params['type']}&email={email}"},
        }


class FakeSupabase:
    def __init__(self):
        self.tables = {
            "profiles": [
                {
                    "id": "mgr-1",
                    "email": "mgr@example.com",
                    "full_name": "Maya Manager",
                    "role": "manager",
                    "department": "Management",
                    "supervisor_id": None,
                    "manager_id": None,
                    "is_active": True,
                    "created_at": "2026-01-01T00:00:00Z",
                },
                {
                    "id": "sup-1",
                    "email": "sup@example.com",
                    "full_name": "Sam Supervisor",
                    "role": "supervisor",
                    "department": "Operations",
                    "supervisor_id": None,
                    "manager_id": "mgr-1",
                    "is_active": True,
                    "created_at": "2026-01-01T00:00:00Z",
                },
                {
                    "id": "emp-1",
                    "email": "emp@example.com",
                    "full_name": "Eli Employee",
                    "role": "employee",
                    "department": "Operations",
                    "supervisor_id": "sup-1",
                    "manager_id": "mgr-1",
                    "is_active": True,
                    "created_at": "2026-01-01T00:00:00Z",
                },
                {
                    "id": "emp-inactive",
                    "email": "inactive@example.com",
                    "full_name": "Inactive User",
                    "role": "employee",
                    "department": "Operations",
                    "supervisor_id": "sup-1",
                    "manager_id": "mgr-1",
                    "is_active": False,
                    "created_at": "2026-01-01T00:00:00Z",
                },
            ],
            "user_profiles": [],
            "employee_hierarchy": [],
            "expenses": [],
            "expense_documents": [],
            "approval_history": [],
            "audit_logs": [],
            "notifications": [],
            "supervisor_limits": [{"supervisor_id": "sup-1", "approval_limit": 1000.0}],
            "financial_ledger": [],
        }
        for p in self.tables["profiles"]:
            self.tables["user_profiles"].append(
                {
                    "user_id": p["id"],
                    "employee_id": p["id"],
                    "full_name": p["full_name"],
                    "email": p["email"],
                    "role": p["role"],
                    "department": p["department"],
                    "superior_id": p["supervisor_id"],
                    "manager_id": p["manager_id"],
                    "account_status": "active" if p["is_active"] else "inactive",
                }
            )
        self.files = {}
        self.storage = FakeStorage(self)
        self.auth = SimpleNamespace(admin=FakeAuthAdmin(self))

    def table(self, name):
        return FakeQuery(self, name)


class FakeUploadFile:
    def __init__(self, filename, content, content_type):
        self.filename = filename
        self._content = content
        self.content_type = content_type

    async def read(self):
        return self._content


class ExpenseApiTests(unittest.TestCase):
    def setUp(self):
        self.fake_db = FakeSupabase()
        main_mod.db.cache_clear()
        self.post_calls: list[dict] = []
        self.patches = [
            patch.object(main_mod, "SUPABASE_URL", "https://example.supabase.co"),
            patch.object(main_mod, "SUPABASE_ANON_KEY", "anon-key"),
            patch.object(main_mod, "SUPABASE_SERVICE_ROLE_KEY", "service-key"),
            patch.object(main_mod, "APP_PUBLIC_URL", "https://expenses.costaffglobal.com"),
            patch.object(main_mod, "SMTP_HOST", ""),
            patch.object(main_mod, "db", return_value=self.fake_db),
            patch("app.main.requests.get", side_effect=self._mock_auth_get),
            patch("app.main.requests.post", side_effect=self._mock_auth_post),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def _mock_auth_get(self, url, headers=None, timeout=10):
        token = (headers or {}).get("Authorization", "").replace("Bearer ", "")
        if token in ("mgr-1", "sup-1", "emp-1", "emp-inactive", "emp-missing"):
            return SimpleNamespace(status_code=200, json=lambda: {"id": token})
        return SimpleNamespace(status_code=401, json=lambda: {"error": "invalid"})

    def _mock_auth_post(self, url, headers=None, params=None, json=None, timeout=10):
        self.post_calls.append({"url": url, "params": params, "json": json})
        return SimpleNamespace(status_code=200)

    def _user(self, uid):
        return main_mod.current_user(f"Bearer {uid}")

    def test_auth_and_profile_limits(self):
        self.assertEqual(main_mod.health(), {"status": "ok"})
        with self.assertRaises(HTTPException) as ctx:
            main_mod.current_user(None)
        self.assertEqual(ctx.exception.status_code, 401)
        with self.assertRaises(HTTPException) as ctx2:
            main_mod.current_user("Bearer emp-inactive")
        self.assertEqual(ctx2.exception.status_code, 403)
        with self.assertRaises(HTTPException) as ctx3:
            main_mod.current_user("Bearer emp-missing")
        self.assertEqual(ctx3.exception.status_code, 403)

        sup_me = main_mod.me(self._user("sup-1"))
        self.assertEqual(sup_me["approval_limit"], 1000.0)

        mgr = self._user("mgr-1")
        people = main_mod.employees(mgr)
        sup_row = next(p for p in people if p["id"] == "sup-1")
        self.assertEqual(sup_row["approval_limit"], 1000.0)

    def test_invite_reset_links_and_delete_404(self):
        mgr = self._user("mgr-1")
        invited = main_mod.invite_employee(
            main_mod.InviteInput(
                email="new@example.com",
                full_name="New Hire",
                role="employee",
                supervisor_id="sup-1",
                manager_id="mgr-1",
            ),
            user=mgr,
        )
        self.assertEqual(invited["id"], "user-5")
        invite_args = self.fake_db.auth.admin.calls[-1]
        self.assertEqual(invite_args["options"], {"redirect_to": "https://expenses.costaffglobal.com/account-setup"})

        main_mod.employee_reset_link("emp-1", user=mgr)
        reset_args = self.fake_db.auth.admin.calls[-1]
        self.assertEqual(reset_args["options"], {"redirect_to": "https://expenses.costaffglobal.com/account-setup?flow=recovery"})

        main_mod.password_reset_request(main_mod.PasswordResetRequest(email="emp@example.com"))
        self.assertEqual(self.post_calls[-1]["params"], {"redirect_to": "https://expenses.costaffglobal.com/account-setup?flow=recovery"})

        with self.assertRaises(HTTPException) as ctx:
            main_mod.delete_employee("nonexistent-id", user=mgr)
        self.assertEqual(ctx.exception.status_code, 404)

    def test_supervisor_forward_without_refund_fields_and_manager_hold_resume(self):
        emp = self._user("emp-1")
        sup = self._user("sup-1")
        mgr = self._user("mgr-1")
        bg = BackgroundTasks()

        exp = main_mod.create_expense(
            main_mod.ExpenseInput(category="Rent", description="Office rent", amount=5000, expense_date=date(2026, 12, 1)),
            background_tasks=bg,
            user=emp,
        )
        # Forward above limit WITHOUT refund fields
        forwarded = main_mod.supervisor_approve(
            exp["id"],
            main_mod.SupervisorDecision(remarks="Over supervisor limit"),
            background_tasks=bg,
            user=sup,
        )
        self.assertEqual(forwarded["status"], "pending_manager")

        # Supervisor cannot hold an expense already forwarded to manager
        with self.assertRaises(HTTPException) as ctx_sup_hold:
            main_mod.hold_expense(exp["id"], main_mod.HoldInput(question="Wait"), background_tasks=bg, user=sup)
        self.assertEqual(ctx_sup_hold.exception.status_code, 409)

        # Manager places it on hold, employee responds -> resumes to pending_manager!
        held = main_mod.hold_expense(exp["id"], main_mod.HoldInput(question="Attach lease addendum"), background_tasks=bg, user=mgr)
        self.assertEqual(held["status"], "on_hold")
        resumed = main_mod.provide_information(exp["id"], main_mod.InformationInput(response="Attached addendum"), background_tasks=bg, user=emp)
        self.assertEqual(resumed["status"], "pending_manager")

        # Manager approves partial amount 3.30 to test Decimal refund precision
        approved = main_mod.manager_decision(
            exp["id"],
            main_mod.ManagerDecision(decision="approve", approved_amount=3.30),
            background_tasks=bg,
            user=mgr,
        )
        self.assertEqual(approved["status"], "approved")

        # Cannot place an approved expense on hold
        with self.assertRaises(HTTPException) as ctx_hold_approved:
            main_mod.hold_expense(exp["id"], main_mod.HoldInput(question="Hold?"), background_tasks=bg, user=mgr)
        self.assertEqual(ctx_hold_approved.exception.status_code, 409)

        # Partial refund 1.10 then exact remaining 2.20 (previously failed due to 3.3 - 1.1 = 2.1999999999999997)
        p1 = main_mod.manager_refund(
            exp["id"],
            main_mod.RefundInput(refunded_amount=1.10, refund_reference="PAY-1", refund_date=date(2026, 12, 2)),
            background_tasks=bg,
            user=mgr,
        )
        self.assertEqual(p1["payment_status"], "partially_paid")

        p2 = main_mod.manager_refund(
            exp["id"],
            main_mod.RefundInput(refunded_amount=2.20, refund_reference="PAY-2", refund_date=date(2026, 12, 3)),
            background_tasks=bg,
            user=mgr,
        )
        self.assertEqual(p2["payment_status"], "paid")
        self.assertEqual(p2["refunded_amount"], 3.3)

    def test_supervisor_within_limit_invoice_and_export_sanitization(self):
        emp = self._user("emp-1")
        sup = self._user("sup-1")
        mgr = self._user("mgr-1")
        bg = BackgroundTasks()

        exp = main_mod.create_expense(
            main_mod.ExpenseInput(category="Office Supplies", description="=SUM(1,2) pens", amount=500, expense_date=date(2026, 12, 1)),
            background_tasks=bg,
            user=emp,
        )
        doc = run_sync_coro(
            main_mod.upload_document(exp["id"], file=FakeUploadFile("bill.pdf", b"%PDF-1.4", "application/pdf"), user=emp)
        )
        self.assertEqual(doc["file_name"], "bill.pdf")

        # Supervisor approval always goes to the manager for the final decision
        approved_by_sup = main_mod.supervisor_approve(
            exp["id"],
            main_mod.SupervisorDecision(remarks="Receipt verified"),
            background_tasks=bg,
            user=sup,
        )
        self.assertEqual(approved_by_sup["status"], "pending_manager")

        # Manager gives the final approval
        refunded = main_mod.manager_decision(
            exp["id"],
            main_mod.ManagerDecision(decision="approve", approved_amount=500),
            background_tasks=bg,
            user=mgr,
        )
        self.assertEqual(refunded["status"], "approved")
        self.assertEqual(refunded["payment_status"], "pending")

        # Manager records the reimbursement so the ledger reflects it
        main_mod.manager_refund(
            exp["id"],
            main_mod.RefundInput(refunded_amount=500, refund_reference="MGR-101", refund_date=date(2026, 12, 2)),
            background_tasks=bg,
            user=mgr,
        )

        # Manager generates invoice -> PDF must contain Eli Employee, NOT Maya Manager
        inv = main_mod.generate_invoice(exp["id"], user=mgr)
        pdf_key = next(k for k in self.fake_db.files if k[1].startswith(f"invoices/{exp['id']}/"))
        pdf_text = extract_pdf_text_bytes(self.fake_db.files[pdf_key])
        self.assertIn(b"Eli Employee", pdf_text)
        self.assertNotIn(b"Maya Manager", pdf_text)
        self.assertIn("signed_url", inv)

        # CSV & XLSX formula-injection sanitization
        csv_resp = main_mod.export_report(format="csv", user=mgr)
        rows = list(csv.DictReader(io.StringIO(csv_resp.body.decode("utf-8"))))
        self.assertEqual(rows[0]["description"], "'=SUM(1,2) pens")

        xlsx_resp = main_mod.export_report(format="xlsx", user=mgr)
        wb = load_workbook(io.BytesIO(xlsx_resp.body))
        ws = wb["Expenses"]
        desc_idx = [cell.value for cell in ws[1]].index("description")
        self.assertEqual(ws[2][desc_idx].value, "'=SUM(1,2) pens")

        pdf_resp = main_mod.export_report(format="pdf", user=mgr)
        self.assertTrue(pdf_resp.body.startswith(b"%PDF-"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
