from __future__ import annotations

import csv
import io
import os
import re
import smtplib
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from email.message import EmailMessage
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import requests
from dotenv import load_dotenv
from fastapi import BackgroundTasks, Depends, FastAPI, File, Header, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel, Field
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from supabase import Client, create_client

load_dotenv(Path(__file__).resolve().parents[1] / '.env')
SUPABASE_URL = os.getenv('SUPABASE_URL', '').rstrip('/')
SUPABASE_ANON_KEY = os.getenv('SUPABASE_ANON_KEY', '')
SUPABASE_SERVICE_ROLE_KEY = os.getenv('SUPABASE_SERVICE_ROLE_KEY', '')
BUCKET = os.getenv('SUPABASE_STORAGE_BUCKET', 'expense-documents')
APP_PUBLIC_URL = os.getenv('APP_PUBLIC_URL', 'http://localhost:3000').rstrip('/')
SMTP_HOST = os.getenv('SMTP_HOST', '')
SMTP_PORT = int(os.getenv('SMTP_PORT', '587'))
SMTP_USERNAME = os.getenv('SMTP_USERNAME', '')
SMTP_PASSWORD = os.getenv('SMTP_PASSWORD', '')
SMTP_FROM_EMAIL = os.getenv('SMTP_FROM_EMAIL', SMTP_USERNAME)
SMTP_USE_SSL = os.getenv('SMTP_USE_SSL', 'false').lower() == 'true'
APP = FastAPI(title='CoStaff Expense Management API', version='1.0.0')
origins = [x.strip() for x in os.getenv('CORS_ORIGINS', 'http://localhost:3000').split(',') if x.strip()]
# Explicitly add localhost:3001 for development
if 'http://localhost:3001' not in origins:
    origins.append('http://localhost:3001')
with open(r'C:\Users\Chethana P\CoStaff\expense-management\backend\cors_debug.txt', 'w') as f:
    f.write(f"CORS Origins loaded: {origins}\n")
# Allow all origins for testing
APP.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=['*'], allow_headers=['*'])
app = APP


@lru_cache(maxsize=1)
def db() -> Client:
    if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
        raise HTTPException(503, 'Supabase is not configured. Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY.')
    return create_client(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)


def current_user(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    if not authorization or not authorization.lower().startswith('bearer '):
        raise HTTPException(401, 'Sign in to continue.')
    if not SUPABASE_URL or not SUPABASE_ANON_KEY:
        raise HTTPException(503, 'Supabase authentication is not configured.')
    token = authorization.split(' ', 1)[1]
    try:
        response = requests.get(f'{SUPABASE_URL}/auth/v1/user', headers={'apikey': SUPABASE_ANON_KEY, 'Authorization': f'Bearer {token}'}, timeout=10)
        if response.status_code != 200:
            raise HTTPException(401, 'Your session is invalid or expired.')
        auth_user = response.json()
        rows = db().table('profiles').select('*').eq('id', auth_user['id']).limit(1).execute().data or []
        profile = rows[0] if rows else None
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(401, 'Could not validate your account.') from exc
    if not profile or not profile.get('is_active'):
        raise HTTPException(403, 'This account is inactive or not provisioned.')
    return profile


def require_roles(*roles: str):
    def dependency(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
        if user['role'] not in roles:
            raise HTTPException(403, 'You do not have permission to perform this action.')
        return user
    return dependency


def audit(actor: dict[str, Any], action: str, entity_type: str, entity_id: str | None = None, details: dict[str, Any] | None = None) -> None:
    db().table('audit_logs').insert({'user_id': actor['id'], 'user_name': actor.get('full_name'), 'action': action, 'affected_record_id': entity_id, 'previous_value': None, 'new_value': {'entity_type': entity_type, **(details or {})}}).execute()


def expense_for_user(expense_id: str, user: dict[str, Any]) -> dict[str, Any]:
    rows = db().table('expenses').select('*').eq('id', expense_id).limit(1).execute().data or []
    if not rows:
        raise HTTPException(404, 'Expense not found.')
    expense = rows[0]
    role = user['role']
    allowed = role in ('manager', 'admin') or expense['employee_id'] == user['id'] or (role == 'supervisor' and expense.get('supervisor_id') == user['id'])
    if not allowed:
        raise HTTPException(403, 'You cannot access this expense.')
    return expense


def visible_expenses(user: dict[str, Any], status: str | None = None) -> list[dict[str, Any]]:
    query = db().table('expenses').select('*').order('created_at', desc=True)
    if user['role'] in ('manager', 'admin'):
        pass
    elif user['role'] == 'employee':
        query = query.eq('employee_id', user['id'])
    elif user['role'] == 'supervisor':
        # Supervisors see expenses assigned to them plus the ones they submitted themselves.
        query = query.or_(f'supervisor_id.eq.{user["id"]},employee_id.eq.{user["id"]}')
    if status:
        query = query.eq('status', status)
    return query.limit(1000).execute().data or []


def notify(recipient_id: str | None, sender_id: str | None, expense_id: str | None, title: str, message: str, kind: str) -> None:
    """Create an in-app notification; notification text must not contain invoice data."""
    if not recipient_id:
        return
    db().table('notifications').insert({'recipient_user_id': recipient_id, 'sender_user_id': sender_id, 'expense_id': expense_id, 'notification_title': title, 'notification_message': message, 'notification_type': kind}).execute()


def email_notification(recipient_id: str | None, subject: str, message: str) -> None:
    """Send a privacy-conscious status email when SMTP is configured; never fail the API action."""
    if not recipient_id or not SMTP_HOST or not SMTP_FROM_EMAIL:
        return
    try:
        rows = db().table('profiles').select('email,full_name,is_active').eq('id', recipient_id).limit(1).execute().data or []
        if not rows or not rows[0].get('email') or not rows[0].get('is_active', True):
            return
        recipient = rows[0]
        mail = EmailMessage()
        mail['Subject'] = subject
        mail['From'] = SMTP_FROM_EMAIL
        mail['To'] = recipient['email']
        mail.set_content(f"Hello {recipient.get('full_name') or 'there'},\n\n{message}\n\nOpen CoStaff Expense Management: {APP_PUBLIC_URL}/expenses\n\nThis is an automated notification.")
        smtp_class = smtplib.SMTP_SSL if SMTP_USE_SSL else smtplib.SMTP
        with smtp_class(SMTP_HOST, SMTP_PORT, timeout=10) as server:
            if not SMTP_USE_SSL:
                server.starttls()
            if SMTP_USERNAME:
                server.login(SMTP_USERNAME, SMTP_PASSWORD)
            server.send_message(mail)
    except Exception as exc:
        # Email is an optional channel; delivery trouble must not undo a saved expense action.
        print(f'Email notification could not be sent: {type(exc).__name__}')


def to_money(value: float | int | str | Decimal | None) -> Decimal:
    """Convert monetary values to 2-decimal Decimal to avoid binary float rounding errors."""
    if value is None:
        return Decimal('0.00')
    return Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def csv_safe(value: Any) -> Any:
    """Neutralize spreadsheet formula prefixes in exported text cells."""
    if not isinstance(value, str):
        return value
    if value and value[0] in ('=', '+', '-', '@', '\t', '\r'):
        return "'" + value
    return value


def queue_email(background_tasks: BackgroundTasks | None, recipient_id: str | None, subject: str, message: str) -> None:
    if background_tasks is not None:
        background_tasks.add_task(email_notification, recipient_id, subject, message)
    else:
        email_notification(recipient_id, subject, message)


def validate_reporting(supervisor_id: str | None, manager_id: str | None, employee_id: str | None = None) -> None:
    if manager_id:
        if manager_id == employee_id:
            raise HTTPException(422, 'An employee cannot be their own manager.')
        managers = db().table('user_profiles').select('role,account_status').eq('user_id', manager_id).limit(1).execute().data or []
        if not managers or managers[0]['role'] != 'manager' or managers[0]['account_status'] != 'active':
            raise HTTPException(422, 'Select an active manager account.')

    if supervisor_id:
        if supervisor_id == employee_id:
            raise HTTPException(422, 'An employee cannot be their own supervisor.')
        supervisors = db().table('user_profiles').select('role,account_status,manager_id').eq('user_id', supervisor_id).limit(1).execute().data or []
        if not supervisors or supervisors[0]['role'] != 'supervisor' or supervisors[0]['account_status'] != 'active':
            raise HTTPException(422, 'Select an active supervisor account.')
        if manager_id and supervisors[0].get('manager_id') != manager_id:
            raise HTTPException(422, 'Select a supervisor assigned to the chosen manager.')

class ExpenseInput(BaseModel):
    category: Literal['Electricity','Water','Internet','Telephone','Gas','Rent','Transportation','Office Supplies','Repairs','Maintenance','Housekeeping','Other']
    description: str = Field(min_length=3, max_length=1000)
    amount: float = Field(gt=0, le=100000000)
    expense_date: date
    supplier_name: str | None = Field(default=None, max_length=200)
    payment_details: dict[str, Any] = Field(default_factory=dict)


class SupervisorDecision(BaseModel):
    remarks: str | None = Field(default=None, max_length=1000)


class RejectionInput(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


class ManagerDecision(BaseModel):
    decision: Literal['approve', 'reject']
    approved_amount: float | None = Field(default=None, gt=0)
    reason: str | None = Field(default=None, max_length=1000)
    remarks: str | None = Field(default=None, max_length=1000)


class HoldInput(BaseModel):
    question: str = Field(min_length=3, max_length=1000)


class InformationInput(BaseModel):
    response: str = Field(min_length=2, max_length=2000)


class InviteInput(BaseModel):
    email: str
    full_name: str = Field(min_length=2, max_length=160)
    role: Literal['employee', 'supervisor', 'manager'] = 'employee'
    department: str | None = Field(default=None, max_length=120)
    supervisor_id: str | None = None
    manager_id: str | None = None
    date_of_joining: date | None = None


class PasswordResetRequest(BaseModel):
    email: str


class ProfileUpdate(BaseModel):
    role: Literal['employee', 'supervisor', 'manager'] | None = None
    supervisor_id: str | None = None
    manager_id: str | None = None
    department: str | None = Field(default=None, max_length=120)
    is_active: bool | None = None
    date_of_joining: date | None = None


class LimitInput(BaseModel):
    approval_limit: float = Field(ge=0, le=100000000)


class RefundInput(BaseModel):
    refunded_amount: float = Field(gt=0)
    refund_reference: str = Field(min_length=2, max_length=120)
    refund_date: date


class ManagerDecisionEdit(BaseModel):
    decision: Literal['approve', 'reject']
    approved_amount: float | None = Field(default=None, gt=0)
    reason: str | None = Field(default=None, max_length=1000)
    remarks: str | None = Field(default=None, max_length=1000)


@APP.get('/health')
def health() -> dict[str, str]:
    return {'status': 'ok'}


@APP.get('/api/v1/me')
def me(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    profile = dict(user)
    if profile.get('role') == 'supervisor':
        limits = db().table('supervisor_limits').select('approval_limit').eq('supervisor_id', profile['id']).limit(1).execute().data or []
        profile['approval_limit'] = float(limits[0]['approval_limit']) if limits else 0.0
    return profile


@APP.post('/api/v1/auth/password-reset-request')
def password_reset_request(payload: PasswordResetRequest) -> dict[str, str]:
    email = payload.email.strip().lower()
    if not re.match(r'^[^@\s]+@[^@\s]+\.[^@\s]+$', email):
        raise HTTPException(422, 'Enter a valid email address.')
    if not SUPABASE_URL or not SUPABASE_ANON_KEY:
        raise HTTPException(503, 'Supabase authentication is not configured.')
    try:
        response = requests.post(
            f'{SUPABASE_URL}/auth/v1/recover',
            headers={'apikey': SUPABASE_ANON_KEY, 'Content-Type': 'application/json'},
            params={'redirect_to': f'{APP_PUBLIC_URL}/account-setup?flow=recovery'},
            json={'email': email},
            timeout=10,
        )
        if response.status_code not in (200, 201, 202, 204):
            raise HTTPException(502, 'Could not send a password reset email.')
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, 'Could not send a password reset email.') from exc
    return {'message': 'If an account exists for this email, a password reset link has been sent.'}


@APP.get('/api/v1/dashboard')
def dashboard(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    expenses = visible_expenses(user)
    totals: dict[str, float] = {}
    statuses: dict[str, int] = {}

    for row in expenses:
        totals[row['category']] = totals.get(row['category'], 0) + float(row['amount'])
        status = str(row['status']).lower()
        statuses[status] = statuses.get(status, 0) + 1

    total_requested = round(sum(float(x['amount']) for x in expenses), 2)
    total_approved = round(sum(float(x.get('approved_amount') or 0) for x in expenses), 2)
    total_refunded = round(sum(float(x.get('refunded_amount') or 0) for x in expenses), 2)
    total_outstanding = round(sum(max(0, float(x.get('approved_amount') or 0) - float(x.get('refunded_amount') or 0)) for x in expenses), 2)

    result = {
        'expense_count': len(expenses),
        'total_requested': total_requested,
        'total_refunded': total_refunded,
        'by_category': totals,
        'by_status': statuses,
        'recent': expenses[:8]
    }

    if user['role'] == 'admin':
        people = db().table('profiles').select('role,is_active').execute().data or []
        active_people = [person for person in people if person.get('is_active')]

        pending_count = sum(count for status, count in statuses.items() if status.startswith('pending'))
        submitted_count = len(expenses)

        result['people_counts'] = {
            'employees': sum(1 for p in active_people if p.get('role') == 'employee'),
            'supervisors': sum(1 for p in active_people if p.get('role') == 'supervisor'),
            'managers': sum(1 for p in active_people if p.get('role') == 'manager'),
            'admins': sum(1 for p in active_people if p.get('role') == 'admin'),
            'total': len(active_people)
        }
        result['expense_status_counts'] = {
            'submitted': submitted_count,
            'pending': pending_count,
            'approved': statuses.get('approved', 0),
            'rejected': statuses.get('rejected', 0),
            'on_hold': statuses.get('on_hold', statuses.get('on-hold', 0)),
            'refunded': statuses.get('refunded', 0)
        }
        result['total_approved'] = total_approved
        result['total_outstanding'] = total_outstanding

    return result

@APP.get('/api/v1/expenses')
def list_expenses(user: dict[str, Any] = Depends(current_user), status: str | None = None, category: str | None = None, search: str | None = None) -> list[dict[str, Any]]:
    rows = visible_expenses(user, status)
    if category:
        rows = [x for x in rows if x['category'] == category]
    if search:
        term = search.casefold()
        rows = [x for x in rows if term in (x['description'] + ' ' + x['category'] + ' ' + (x.get('supplier_name') or '')).casefold()]
    return rows


@APP.post('/api/v1/expenses', status_code=201)
def create_expense(payload: ExpenseInput, background_tasks: BackgroundTasks, user: dict[str, Any] = Depends(require_roles('employee', 'supervisor', 'manager'))):
    if user['role'] == 'manager':
        # Managers sit at the top of the approval chain: their requests are recorded directly as approved.
        row = {'employee_id': user['id'], 'supervisor_id': None, 'manager_id': user['id'], **payload.model_dump(mode='json'), 'status': 'approved', 'approved_amount': payload.amount, 'payment_status': 'pending'}
        result = db().table('expenses').insert(row).execute().data[0]
        db().table('approval_history').insert({'expense_id': result['id'], 'actor_id': user['id'], 'action': 'submitted', 'amount': payload.amount}).execute()
        db().table('approval_history').insert({'expense_id': result['id'], 'actor_id': user['id'], 'action': 'approved', 'amount': payload.amount, 'reason': 'Self-submitted by manager.'}).execute()
        audit(user, 'expense_submitted', 'expense', result['id'], {'amount': payload.amount, 'category': payload.category})
        return result
    if not user.get('manager_id'):
        raise HTTPException(409, 'Ask a manager to be assigned to your account before submitting an expense.')
    if user['role'] == 'supervisor' and not user.get('supervisor_id'):
        # A supervisor without an assigned supervisor sends the request straight to the manager.
        row = {'employee_id': user['id'], 'supervisor_id': None, 'manager_id': user.get('manager_id'), **payload.model_dump(mode='json'), 'status': 'pending_manager'}
        result = db().table('expenses').insert(row).execute().data[0]
        db().table('approval_history').insert({'expense_id': result['id'], 'actor_id': user['id'], 'action': 'submitted', 'amount': payload.amount}).execute()
        audit(user, 'expense_submitted', 'expense', result['id'], {'amount': payload.amount, 'category': payload.category})
        queue_email(background_tasks, user.get('manager_id'), 'Expense awaiting your review', 'A supervisor without an assigned supervisor submitted an expense that is waiting for your review.')
        return result
    if not user.get('supervisor_id'):
        raise HTTPException(409, 'Ask your manager to assign a supervisor before submitting an expense.')
    validate_reporting(user.get('supervisor_id'), user.get('manager_id'), user['id'])
    row = {'employee_id': user['id'], 'supervisor_id': user.get('supervisor_id'), 'manager_id': user.get('manager_id'), **payload.model_dump(mode='json'), 'status': 'pending_supervisor'}
    result = db().table('expenses').insert(row).execute().data[0]
    db().table('approval_history').insert({'expense_id': result['id'], 'actor_id': user['id'], 'action': 'submitted', 'amount': payload.amount}).execute()
    audit(user, 'expense_submitted', 'expense', result['id'], {'amount': payload.amount, 'category': payload.category})
    queue_email(background_tasks, user.get('supervisor_id'), 'Expense awaiting your review', 'An expense was submitted and is waiting for your review.')
    return result


@APP.get('/api/v1/expenses/{expense_id}')
def get_expense(expense_id: str, user: dict[str, Any] = Depends(current_user)):
    return expense_for_user(expense_id, user)


@APP.post('/api/v1/expenses/{expense_id}/documents', status_code=201)
async def upload_document(expense_id: str, file: UploadFile = File(...), user: dict[str, Any] = Depends(current_user)):
    expense = expense_for_user(expense_id, user)
    if user['role'] != 'employee' or expense['employee_id'] != user['id']:
        if user['role'] != 'supervisor' or expense['status'] != 'on_hold':
            raise HTTPException(403, 'Only the expense owner or a supervisor reviewing an on-hold expense can upload a document.')
    allowed = {'application/pdf', 'image/jpeg', 'image/png'}
    if file.content_type not in allowed:
        raise HTTPException(415, 'Upload a PDF, JPG, or PNG file.')
    content = await file.read()
    if not content or len(content) > 10 * 1024 * 1024:
        raise HTTPException(413, 'Files must be between 1 byte and 10 MB.')
    safe_name = re.sub(r'[^A-Za-z0-9._-]', '_', file.filename or 'bill')[:100]
    path = f"{expense_id}/{uuid.uuid4()}-{safe_name}"
    try:
        db().storage.from_(BUCKET).upload(path, content, file_options={'content-type': file.content_type, 'upsert': 'false'})
        record = db().table('expense_documents').insert({'expense_id': expense_id, 'uploaded_by': user['id'], 'storage_path': path, 'file_name': safe_name, 'content_type': file.content_type}).execute().data[0]
        audit(user, 'expense_document_uploaded', 'expense_document', record['id'], {'expense_id': expense_id})
        return record
    except Exception as exc:
        raise HTTPException(502, 'Could not store the uploaded document.') from exc


@APP.get('/api/v1/expenses/{expense_id}/documents')
def expense_documents(expense_id: str, user: dict[str, Any] = Depends(current_user)):
    expense_for_user(expense_id, user)
    records = db().table('expense_documents').select('*').eq('expense_id', expense_id).execute().data or []
    for record in records:
        signed = db().storage.from_(BUCKET).create_signed_url(record['storage_path'], 300)
        record['signed_url'] = signed.get('signedURL') or signed.get('signedUrl')
    return records


@APP.post('/api/v1/expenses/{expense_id}/supervisor-approve')
def supervisor_approve(expense_id: str, payload: SupervisorDecision, background_tasks: BackgroundTasks, user: dict[str, Any] = Depends(require_roles('supervisor'))):
    expense = expense_for_user(expense_id, user)
    if expense['status'] != 'pending_supervisor':
        raise HTTPException(409, 'This expense is no longer awaiting supervisor review.')
    remarks = (payload.remarks or '').strip() or 'Approved by supervisor; awaiting manager approval.'
    db().table('expenses').update({'status': 'pending_manager', 'approver_id': user['id'], 'remarks': remarks}).eq('id', expense_id).execute()
    db().table('approval_history').insert({'expense_id': expense_id, 'actor_id': user['id'], 'action': 'approved_by_supervisor', 'reason': remarks}).execute()
    audit(user, 'expense_approved_by_supervisor', 'expense', expense_id)
    queue_email(background_tasks, expense.get('manager_id'), 'Expense awaiting manager approval', 'A supervisor approved an expense and requested your final approval.')
    return {'status': 'pending_manager', 'message': 'Approved by supervisor and sent to the manager for final approval.'}


@APP.post('/api/v1/expenses/{expense_id}/supervisor-reject')
def supervisor_reject(expense_id: str, payload: RejectionInput, background_tasks: BackgroundTasks, user: dict[str, Any] = Depends(require_roles('supervisor'))):
    expense = expense_for_user(expense_id, user)
    if expense['status'] != 'pending_supervisor':
        raise HTTPException(409, 'This expense is no longer awaiting supervisor review.')
    reason = payload.reason.strip()
    if len(reason) < 3:
        raise HTTPException(422, 'A rejection reason is required.')
    result = db().table('expenses').update({'status': 'rejected', 'rejection_reason': reason, 'approver_id': user['id']}).eq('id', expense_id).execute().data[0]
    db().table('approval_history').insert({'expense_id': expense_id, 'actor_id': user['id'], 'action': 'rejected', 'reason': reason}).execute()
    audit(user, 'expense_rejected', 'expense', expense_id, {'reason': reason})
    queue_email(background_tasks, expense.get('employee_id'), 'Your expense was declined', 'Your supervisor declined your expense. Sign in to CoStaff to review the decision.')
    return result


@APP.post('/api/v1/expenses/{expense_id}/manager-decision')
def manager_decision(expense_id: str, payload: ManagerDecision, background_tasks: BackgroundTasks, user: dict[str, Any] = Depends(require_roles('manager'))):
    expense = expense_for_user(expense_id, user)
    if expense['employee_id'] == user['id']:
        raise HTTPException(403, 'You cannot approve your own expense request.')
    if expense['status'] != 'pending_manager':
        raise HTTPException(409, 'This expense is not awaiting manager approval.')
    if payload.decision == 'reject' and not (payload.reason or '').strip():
        raise HTTPException(422, 'A rejection reason is required.')
    if payload.decision == 'approve' and payload.approved_amount is not None and to_money(payload.approved_amount) > to_money(expense['amount']):
        raise HTTPException(422, 'Approved amount cannot exceed the requested amount.')
    status = 'approved' if payload.decision == 'approve' else 'rejected'
    update = {'status': status, 'approved_amount': payload.approved_amount or (expense['amount'] if status == 'approved' else None), 'payment_status': 'pending' if status == 'approved' else 'not_paid', 'rejection_reason': payload.reason.strip() if status == 'rejected' and payload.reason else None, 'approver_id': user['id'], 'remarks': payload.remarks}
    result = db().table('expenses').update(update).eq('id', expense_id).execute().data[0]
    db().table('approval_history').insert({'expense_id': expense_id, 'actor_id': user['id'], 'action': 'approved' if status == 'approved' else 'rejected', 'reason': payload.reason or payload.remarks, 'amount': update['approved_amount']}).execute()
    audit(user, f'expense_{status}', 'expense', expense_id, {'reason': payload.reason})
    queue_email(background_tasks, expense.get('employee_id'), 'Your expense was approved' if status == 'approved' else 'Your expense was declined', 'Your manager approved your expense. Sign in to CoStaff to review the next steps.' if status == 'approved' else 'Your manager declined your expense. Sign in to CoStaff to review the decision.')
    return result


@APP.put('/api/v1/expenses/{expense_id}/manager-decision')
def edit_manager_decision(expense_id: str, payload: ManagerDecisionEdit, background_tasks: BackgroundTasks, user: dict[str, Any] = Depends(require_roles('manager'))):
    expense = expense_for_user(expense_id, user)
    if expense['employee_id'] == user['id']:
        raise HTTPException(403, 'You cannot edit your own expense decision.')
    if expense['status'] not in ('approved', 'rejected', 'refunded'):
        raise HTTPException(409, 'Only approved, rejected, or refunded expenses can have their decisions edited.')
    if payload.decision == 'reject' and not (payload.reason or '').strip():
        raise HTTPException(422, 'A rejection reason is required.')
    if payload.decision == 'approve' and payload.approved_amount is not None and to_money(payload.approved_amount) > to_money(expense['amount']):
        raise HTTPException(422, 'Approved amount cannot exceed the requested amount.')
    status = 'approved' if payload.decision == 'approve' else 'rejected'
    update = {'status': status, 'approved_amount': payload.approved_amount or (expense['amount'] if status == 'approved' else None), 'payment_status': 'pending' if status == 'approved' else 'not_paid', 'rejection_reason': payload.reason.strip() if status == 'rejected' and payload.reason else None, 'approver_id': user['id'], 'remarks': payload.remarks}
    if status == 'rejected':
        update['refunded_amount'] = None
        update['refund_reference'] = None
        update['refund_date'] = None
        update['payment_status'] = 'not_paid'
    result = db().table('expenses').update(update).eq('id', expense_id).execute().data[0]
    db().table('approval_history').insert({'expense_id': expense_id, 'actor_id': user['id'], 'action': 'edited_decision', 'reason': payload.reason or payload.remarks, 'amount': update['approved_amount']}).execute()
    audit(user, f'expense_decision_edited_to_{status}', 'expense', expense_id, {'reason': payload.reason})
    queue_email(background_tasks, expense.get('employee_id'), 'Your expense decision was updated', 'A manager updated the decision on your expense. Sign in to CoStaff to review the changes.')
    return result


@APP.post('/api/v1/expenses/{expense_id}/hold')
def hold_expense(expense_id: str, payload: HoldInput, background_tasks: BackgroundTasks, user: dict[str, Any] = Depends(require_roles('supervisor', 'manager'))):
    expense = expense_for_user(expense_id, user)
    if expense['status'] not in ('pending_supervisor', 'pending_manager'):
        raise HTTPException(409, 'Only pending expenses can be placed on hold.')
    if user['role'] == 'supervisor' and expense['status'] != 'pending_supervisor':
        raise HTTPException(409, 'This expense is already awaiting manager review.')
    question = payload.question.strip()
    if len(question) < 3:
        raise HTTPException(422, 'A question is required to put an expense on hold.')
    updated = db().table('expenses').update({'status': 'on_hold', 'information_request': question, 'approver_id': user['id']}).eq('id', expense_id).execute().data[0]
    db().table('approval_history').insert({'expense_id': expense_id, 'actor_id': user['id'], 'action': 'held', 'reason': question}).execute()
    audit(user, 'expense_put_on_hold', 'expense', expense_id)
    queue_email(background_tasks, expense.get('employee_id'), 'More information needed for your expense', 'Your expense is on hold while your approver waits for more information. Sign in to CoStaff to review the request.')
    return updated


@APP.post('/api/v1/expenses/{expense_id}/information')
def provide_information(expense_id: str, payload: InformationInput, background_tasks: BackgroundTasks, user: dict[str, Any] = Depends(current_user)):
    expense = expense_for_user(expense_id, user)
    if expense['employee_id'] != user['id'] or expense['status'] != 'on_hold':
        raise HTTPException(409, 'This expense is not waiting for information from you.')
    response_text = payload.response.strip()
    if len(response_text) < 2:
        raise HTTPException(422, 'Please provide the requested information.')
    history = db().table('approval_history').select('action').eq('expense_id', expense_id).execute().data or []
    was_at_manager = (
        (expense.get('approver_id') is not None and expense.get('approver_id') == expense.get('manager_id'))
        or any(item.get('action') == 'forwarded' for item in history)
    )
    next_status = 'pending_manager' if was_at_manager else 'pending_supervisor'
    reviewer_id = expense.get('manager_id') if was_at_manager else expense.get('supervisor_id')
    updated = db().table('expenses').update({'status': next_status, 'information_request': None, 'remarks': response_text}).eq('id', expense_id).execute().data[0]
    db().table('approval_history').insert({'expense_id': expense_id, 'actor_id': user['id'], 'action': 'info_provided', 'reason': response_text}).execute()
    audit(user, 'expense_information_provided', 'expense', expense_id)
    queue_email(background_tasks, reviewer_id, 'Employee provided requested information', 'An employee added information to an expense that is ready for review.')
    return updated


@APP.post('/api/v1/expenses/{expense_id}/refund')
def manager_refund(expense_id: str, payload: RefundInput, background_tasks: BackgroundTasks, user: dict[str, Any] = Depends(require_roles('manager'))):
    expense = expense_for_user(expense_id, user)
    if expense['employee_id'] == user['id']:
        raise HTTPException(403, 'You cannot reimburse your own expense request.')
    if expense['status'] not in ('approved', 'refunded'):
        raise HTTPException(409, 'Only approved expenses can be reimbursed.')
    approved = to_money(expense.get('approved_amount') or 0)
    already_refunded = to_money(expense.get('refunded_amount') or 0)
    paying = to_money(payload.refunded_amount)
    if paying <= Decimal('0.00'):
        raise HTTPException(422, 'Refund amount must be greater than zero.')
    if paying > approved - already_refunded:
        raise HTTPException(422, 'Refund cannot exceed the outstanding approved amount.')
    total_refunded = already_refunded + paying
    ref = payload.refund_reference.strip()
    if len(ref) < 2:
        raise HTTPException(422, 'A payment reference is required.')
    result = db().table('expenses').update({'status': 'refunded', 'refunded_amount': float(total_refunded), 'payment_status': 'paid' if total_refunded >= approved else 'partially_paid', 'refund_reference': ref, 'refund_date': payload.refund_date.isoformat(), 'approver_id': user['id']}).eq('id', expense_id).execute().data[0]
    db().table('approval_history').insert({'expense_id': expense_id, 'actor_id': user['id'], 'action': 'refunded', 'amount': float(paying), 'reason': ref}).execute()
    audit(user, 'manager_refund_recorded', 'expense', expense_id)
    queue_email(background_tasks, expense.get('employee_id'), 'Your reimbursement was updated', 'A manager recorded a reimbursement for your approved expense. Sign in to CoStaff to review the payment status.')
    return result


@APP.get('/api/v1/ledger')
def ledger(user: dict[str, Any] = Depends(current_user)):
    query = db().table('financial_ledger').select('*').order('transaction_date', desc=True).limit(1000)
    if user['role'] in ('manager', 'admin'):
        pass
    elif user['role'] == 'employee': query = query.eq('employee_id', user['id'])
    elif user['role'] == 'supervisor':
        # Supervisors see their team's ledger plus their own transactions.
        query = query.or_(f'supervisor_id.eq.{user["id"]},employee_id.eq.{user["id"]}')
    return query.execute().data or []


@APP.get('/api/v1/notifications')
def notifications(user: dict[str, Any] = Depends(current_user)):
    return db().table('notifications').select('*').eq('recipient_user_id', user['id']).order('created_at', desc=True).limit(100).execute().data or []


@APP.post('/api/v1/notifications/{notification_id}/read')
def mark_notification_read(notification_id: str, user: dict[str, Any] = Depends(current_user)):
    rows = db().table('notifications').update({'is_read': True}).eq('notification_id', notification_id).eq('recipient_user_id', user['id']).execute().data or []
    if not rows:
        raise HTTPException(404, 'Notification not found.')
    return rows[0]


@APP.get('/api/v1/employees')
def employees(user: dict[str, Any] = Depends(current_user)):
    query = db().table('profiles').select(
        'id,employee_code,email,full_name,role,department,supervisor_id,manager_id,is_active,created_at,date_of_joining,onboarded_at'
    ).order('full_name')

    if user['role'] in ('manager', 'admin'):
        pass
    elif user['role'] == 'employee':
        query = query.eq('id', user['id'])
    elif user['role'] == 'supervisor':
        query = query.eq('supervisor_id', user['id'])

    people = query.execute().data or []

    # Count all expense requests for each employee.
    for person in people:
        count_result = (
            db().table('expenses')
            .select('id', count='exact', head=True)
            .eq('employee_id', person['id'])
            .execute()
        )
        person['expense_request_count'] = count_result.count or 0

    # Preserve supervisor approval limits for managers.
    if user['role'] == 'manager':
        limit_rows = db().table('supervisor_limits').select(
            'supervisor_id,approval_limit'
        ).execute().data or []

        limits = {
            row['supervisor_id']: float(row['approval_limit'])
            for row in limit_rows
        }

        for person in people:
            if person.get('role') == 'supervisor':
                person['approval_limit'] = limits.get(person['id'], 0.0)

    return people

@APP.post('/api/v1/employees/invite', status_code=201)
def invite_employee(payload: InviteInput, user: dict[str, Any] = Depends(require_roles('admin'))):
    try:
        if payload.role == 'manager':
            manager_id = None
            validate_reporting(payload.supervisor_id, None)
        else:
            manager_id = payload.manager_id
            if not manager_id:
                raise HTTPException(422, 'Select an active manager for this employee.')
            validate_reporting(payload.supervisor_id, manager_id)
        generated = db().auth.admin.generate_link({'type': 'invite', 'email': payload.email, 'options': {'redirect_to': f'{APP_PUBLIC_URL}/account-setup'}})
        generated_user = generated.get('user') if isinstance(generated, dict) else getattr(generated, 'user', None)
        properties = generated.get('properties', {}) if isinstance(generated, dict) else getattr(generated, 'properties', {})
        invite = generated_user or (properties.get('user') if isinstance(properties, dict) else getattr(properties, 'user', None))
        employee_id = str(invite.id if hasattr(invite, 'id') else invite['id'])
        db().table('employee_hierarchy').insert({'employee_id': employee_id, 'employee_name': payload.full_name, 'employee_email': payload.email, 'employee_role': payload.role, 'superior_id': payload.supervisor_id, 'manager_id': manager_id, 'department': payload.department, 'account_status': 'active'}).execute()
        profile = {'user_id': employee_id, 'employee_id': employee_id, 'email': payload.email, 'full_name': payload.full_name, 'role': payload.role, 'department': payload.department, 'superior_id': payload.supervisor_id, 'manager_id': manager_id, 'account_status': 'active', 'date_of_joining': payload.date_of_joining.isoformat() if payload.date_of_joining else None}
        db().table('user_profiles').insert(profile).execute()
        hierarchy_rows = db().table('employee_hierarchy').select('employee_code').eq('employee_id', employee_id).limit(1).execute().data or []
        employee_code = hierarchy_rows[0].get('employee_code') if hierarchy_rows else None
        notify(employee_id, user['id'], None, 'Your CoStaff account is ready', 'Your account was created. Contact your manager for secure sign-in instructions.', 'account')
        audit(user, 'employee_invited', 'profile', employee_id, {'role': payload.role})
        action_link = properties.get('action_link') if isinstance(properties, dict) else getattr(properties, 'action_link', None)
        return {**profile, 'id': employee_id, 'employee_code': employee_code, 'onboarded_at': datetime.now(timezone.utc).isoformat(), 'is_active': True, 'activation_link': action_link}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, 'Could not invite this user. Check the email and reporting assignments.') from exc


@APP.patch('/api/v1/employees/{profile_id}')
def update_employee(profile_id: str, payload: ProfileUpdate, user: dict[str, Any] = Depends(require_roles('admin'))):
    changes = payload.model_dump(exclude_unset=True, mode='json')
    if profile_id == user['id'] and changes.get('is_active') is False:
        raise HTTPException(422, 'You cannot deactivate your own admin account.')
    if 'is_active' in changes:
        changes['account_status'] = 'active' if changes.pop('is_active') else 'inactive'
    if 'supervisor_id' in changes:
        changes['superior_id'] = changes.pop('supervisor_id')
    if not changes:
        raise HTTPException(422, 'No profile changes provided.')
    existing = db().table('user_profiles').select('role,superior_id,manager_id').eq('user_id', profile_id).limit(1).execute().data or []
    if not existing:
        raise HTTPException(404, 'Employee not found.')
    if existing[0].get('role') == 'admin':
        raise HTTPException(403, 'Admin accounts cannot be modified through employee management.')
    if changes.get('role') == 'manager' and 'manager_id' not in changes:
        changes['manager_id'] = None
    validate_reporting(changes.get('superior_id', existing[0].get('superior_id')), changes.get('manager_id', existing[0].get('manager_id')), profile_id)
    result = db().table('user_profiles').update(changes).eq('user_id', profile_id).execute().data
    if not result:
        raise HTTPException(404, 'Employee not found.')
    audit(user, 'profile_updated', 'profile', profile_id, changes)
    notify(profile_id, user['id'], None, 'Your account was updated', 'A manager updated your account or reporting assignment. Sign in to review your profile.', 'account')
    profile = db().table('profiles').select('*').eq('id', profile_id).single().execute().data
    return profile


@APP.post('/api/v1/employees/{profile_id}/reset-link')
def employee_reset_link(profile_id: str, user: dict[str, Any] = Depends(require_roles('admin'))):
    rows = db().table('user_profiles').select('email,role').eq('user_id', profile_id).limit(1).execute().data or []
    if not rows:
        raise HTTPException(404, 'Employee not found.')
    if rows[0].get('role') == 'admin':
        raise HTTPException(403, 'Admin account reset is not available through employee management.')
    try:
        generated = db().auth.admin.generate_link({'type': 'recovery', 'email': rows[0]['email'], 'options': {'redirect_to': f'{APP_PUBLIC_URL}/account-setup?flow=recovery'}})
        properties = generated.get('properties', {}) if isinstance(generated, dict) else getattr(generated, 'properties', {})
        action_link = properties.get('action_link') if isinstance(properties, dict) else getattr(properties, 'action_link', None)
        if not action_link:
            raise ValueError('Auth provider did not return a recovery link.')
        notify(profile_id, user['id'], None, 'Sign-in reset link prepared', 'A manager prepared a secure sign-in reset link for your account. Contact your manager for access.', 'account')
        audit(user, 'credential_reset_link_generated', 'profile', profile_id)
        return {'action_link': action_link}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, 'Could not create a secure reset link.') from exc

@APP.delete('/api/v1/employees/{profile_id}', status_code=204)
def delete_employee(profile_id: str, user: dict[str, Any] = Depends(require_roles('admin'))):
    if profile_id == user['id']:
        raise HTTPException(422, 'You cannot delete your own manager account.')
    target = db().table('user_profiles').select('full_name,role').eq('user_id', profile_id).limit(1).execute().data or []
    if not target:
        raise HTTPException(404, 'Employee not found.')
    if target[0].get('role') == 'admin':
        raise HTTPException(403, 'Admin accounts cannot be deactivated through employee management.')
    db().table('user_profiles').update({'account_status': 'inactive'}).eq('user_id', profile_id).execute()
    notify(profile_id, user['id'], None, 'Your account was deactivated', 'A manager deactivated your CoStaff account.', 'account')
    audit(user, 'account_deactivated', 'profile', profile_id)
    return Response(status_code=204)


@APP.put('/api/v1/supervisor-limits/{supervisor_id}')
def set_supervisor_limit(supervisor_id: str, payload: LimitInput, user: dict[str, Any] = Depends(require_roles('admin'))):
    result = db().table('supervisor_limits').upsert({'supervisor_id': supervisor_id, 'approval_limit': payload.approval_limit, 'updated_by': user['id'], 'updated_at': datetime.now(timezone.utc).isoformat()}).execute().data[0]
    audit(user, 'supervisor_limit_updated', 'supervisor_limit', supervisor_id, {'approval_limit': payload.approval_limit})
    return result


def report_rows(user: dict[str, Any]) -> list[dict[str, Any]]:
    return visible_expenses(user)


@APP.get('/api/v1/reports/summary')
def report_summary(user: dict[str, Any] = Depends(current_user)):
    rows = report_rows(user)
    by_category: dict[str, float] = {}
    by_month: dict[str, float] = {}
    by_status: dict[str, int] = {}
    by_employee: dict[str, float] = {}
    for item in rows:
        by_category[item['category']] = by_category.get(item['category'], 0) + float(item['amount'])
        month = str(item['expense_date'])[:7]
        by_month[month] = by_month.get(month, 0) + float(item['amount'])
        by_status[item['status']] = by_status.get(item['status'], 0) + 1
        employee = item.get('employee_name') or item['employee_id']
        by_employee[employee] = by_employee.get(employee, 0) + float(item['amount'])
    people_query = db().table('profiles').select('id,department')
    if user['role'] in ('manager', 'admin'):
        pass
    elif user['role'] == 'employee': people_query = people_query.eq('id', user['id'])
    elif user['role'] == 'supervisor': people_query = people_query.eq('supervisor_id', user['id'])
    departments = {p['id']: p.get('department') or 'Unassigned' for p in (people_query.execute().data or [])}
    by_department: dict[str, float] = {}
    for item in rows:
        department = departments.get(item['employee_id'], 'Unassigned')
        by_department[department] = by_department.get(department, 0) + float(item['amount'])
    return {'by_category': by_category, 'by_month': dict(sorted(by_month.items())), 'by_status': by_status, 'by_employee': by_employee, 'by_department': by_department, 'pending_approvals': sum(1 for x in rows if x['status'] in ('pending_supervisor','pending_manager')), 'outstanding_reimbursements': round(sum(max(0, float(x.get('approved_amount') or 0)-float(x.get('refunded_amount') or 0)) for x in rows),2)}


@APP.get('/api/v1/reports/export')
def export_report(format: Literal['csv','xlsx','pdf'] = Query('csv'), user: dict[str, Any] = Depends(current_user)):
    rows = report_rows(user)
    fields = ['id','employee_id','supervisor_id','manager_id','category','description','amount','approved_amount','refunded_amount','invoice_number','status','expense_date','approver_id','remarks']
    if format == 'csv':
        stream = io.StringIO(); writer = csv.DictWriter(stream, fieldnames=fields, extrasaction='ignore'); writer.writeheader()
        for row in rows:
            writer.writerow({k: csv_safe(row.get(k)) for k in fields})
        return Response(stream.getvalue(), media_type='text/csv', headers={'Content-Disposition':'attachment; filename="expense-report.csv"'})
    if format == 'xlsx':
        from openpyxl import Workbook
        workbook = Workbook(); sheet = workbook.active; sheet.title = 'Expenses'; sheet.append(fields)
        for row in rows: sheet.append([csv_safe(str(row.get(k) or '')) for k in fields])
        output = io.BytesIO(); workbook.save(output)
        return Response(output.getvalue(), media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', headers={'Content-Disposition':'attachment; filename="expense-report.xlsx"'})
    output = io.BytesIO(); pdf = canvas.Canvas(output, pagesize=letter); y = 750
    pdf.setFont('Helvetica-Bold', 14); pdf.drawString(40, y, 'CoStaff Expense Report'); y -= 26; pdf.setFont('Helvetica', 8)
    for row in rows:
        line = f"{row.get('expense_date')} | {row.get('category')} | {float(row.get('amount') or 0):.2f} | {row.get('status')} | {row.get('description','')[:48]}"
        pdf.drawString(40, y, line); y -= 14
        if y < 45: pdf.showPage(); y=750; pdf.setFont('Helvetica',8)
    pdf.save()
    return Response(output.getvalue(), media_type='application/pdf', headers={'Content-Disposition':'attachment; filename="expense-report.pdf"'})


@APP.post('/api/v1/expenses/{expense_id}/invoice')
def generate_invoice(expense_id: str, user: dict[str, Any] = Depends(current_user)):
    expense = expense_for_user(expense_id, user)
    if expense['status'] not in ('approved','refunded'):
        raise HTTPException(409, 'Invoices are available after approval.')
    employee_name = expense.get('employee_name')
    if not employee_name:
        emp_rows = db().table('profiles').select('full_name').eq('id', expense['employee_id']).limit(1).execute().data or []
        employee_name = emp_rows[0].get('full_name') if emp_rows else 'Employee'
    invoice_number = expense.get('invoice_number') or f"CS-{datetime.now().year}-{expense_id[:8].upper()}"
    output = io.BytesIO(); pdf = canvas.Canvas(output, pagesize=letter)
    pdf.setFont('Helvetica-Bold', 20); pdf.drawString(48, 740, 'CoStaff Expense Invoice')
    pdf.setFont('Helvetica', 11)
    lines = [('Invoice', invoice_number), ('Employee', employee_name), ('Category', expense['category']), ('Description', expense['description']), ('Supplier', expense.get('supplier_name') or '-'), ('Expense date', str(expense['expense_date'])), ('Requested', f"{float(expense['amount']):.2f}"), ('Approved', f"{float(expense.get('approved_amount') or 0):.2f}"), ('Status', expense['status'])]
    y=690
    for label,value in lines:
        pdf.drawString(48,y,label+':'); pdf.drawString(180,y,str(value)[:90]); y-=28
    pdf.save(); path=f"invoices/{expense_id}/{invoice_number}.pdf"
    db().storage.from_(BUCKET).upload(path, output.getvalue(), file_options={'content-type':'application/pdf','upsert':'true'})
    db().table('expenses').update({'invoice_number':invoice_number,'invoice_path':path}).eq('id',expense_id).execute()
    signed=db().storage.from_(BUCKET).create_signed_url(path,300)
    audit(user,'invoice_generated','expense',expense_id,{'invoice_number':invoice_number})
    return {'invoice_number':invoice_number,'signed_url':signed.get('signedURL') or signed.get('signedUrl')}
