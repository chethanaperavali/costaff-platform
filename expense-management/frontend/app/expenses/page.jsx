'use client';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createClient } from '@supabase/supabase-js';

class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

const demoManager = { id: 'demo-manager', full_name: 'Taylor Morgan', email: 'manager.demo@example.com', role: 'manager', department: 'Operations', is_active: true };
const demoSupervisor = { id: 'demo-supervisor', full_name: 'Alex Rivera', email: 'supervisor.demo@example.com', role: 'supervisor', department: 'Operations', manager_id: demoManager.id, is_active: true, approval_limit: 2000 };
const demoEmployee = { id: 'demo-employee', full_name: 'Sam Lee', email: 'employee.demo@example.com', role: 'employee', department: 'Operations', supervisor_id: demoSupervisor.id, manager_id: demoManager.id, is_active: true };
const demoEmployees = [demoManager, demoSupervisor, demoEmployee];
const demoDate = new Date().toISOString().slice(0, 10);
const demoInitialExpenses = [
  { id: 'demo-expense-001', employee_id: demoEmployee.id, employee_name: demoEmployee.full_name, supervisor_id: demoSupervisor.id, manager_id: demoManager.id, category: 'Electricity', description: 'Office utility bill (sample record)', amount: 4500, approved_amount: null, refunded_amount: 0, expense_date: demoDate, supplier_name: 'Sample Utilities', status: 'pending_manager', payment_status: 'pending' },
  { id: 'demo-expense-002', employee_id: demoEmployee.id, employee_name: demoEmployee.full_name, supervisor_id: demoSupervisor.id, manager_id: demoManager.id, category: 'Office Supplies', description: 'Stationery purchase (sample record)', amount: 1250, approved_amount: 1250, refunded_amount: 500, expense_date: demoDate, supplier_name: 'Sample Stationery', status: 'refunded', payment_status: 'partially_refunded' },
  { id: 'demo-expense-003', employee_id: demoEmployee.id, employee_name: demoEmployee.full_name, supervisor_id: demoSupervisor.id, manager_id: demoManager.id, category: 'Transportation', description: 'Local travel to client meeting (sample record)', amount: 2800, approved_amount: null, refunded_amount: 0, expense_date: demoDate, supplier_name: 'Sample Transit', status: 'pending_supervisor', payment_status: 'pending' },
];
const demoOnlyMode = false;
const demoInitialData = {
  expense_count: demoInitialExpenses.length,
  total_requested: 8550,
  total_refunded: 500,
  by_category: { Electricity: 4500, 'Office Supplies': 1250, Transportation: 2800 },
  by_status: { pending_manager: 1, pending_supervisor: 1, refunded: 1 },
  recent: demoInitialExpenses,
};
const demoLedgerData = [{ transaction_id: 'demo-ledger-001', transaction_date: demoDate, employee_name: 'Sam Lee', expense_type: 'Office Supplies', transaction_type: 'refund', requested_amount: 1250, approved_amount: 1250, refunded_amount: 500, payment_reference: 'DEMO-REF-001' }];
const demoReport = { pending_approvals: 1, by_category: { Electricity: 4500, 'Office Supplies': 1250, Transportation: 2800 }, by_employee: { 'Sam Lee': 8550 }, by_department: { Operations: 8550 }, by_month: { 'This month': 8550 }, outstanding_reimbursements: 750 };
const categories = ['Electricity', 'Water', 'Internet', 'Telephone', 'Gas', 'Rent', 'Transportation', 'Office Supplies', 'Repairs', 'Maintenance', 'Housekeeping', 'Other'];
const demoEnabled = false;
const authConfigured = Boolean(process.env.NEXT_PUBLIC_SUPABASE_URL && process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY);
let sb = null;
function supabase() {
  if (!sb) sb = createClient(process.env.NEXT_PUBLIC_SUPABASE_URL, process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY);
  return sb;
}
const configuredApi = process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, '');
const api = configuredApi || (process.env.NODE_ENV === 'development' ? 'http://localhost:8000' : '');
if (process.env.NODE_ENV === 'production' && !api && !demoOnlyMode) throw new Error('NEXT_PUBLIC_API_URL must be set for production.');

export default function Home() {
  const [marketingUrl, setMarketingUrl] = useState('https://costaffglobal.com');
  const [demoMode, setDemoMode] = useState(demoOnlyMode);
  const [token, setToken] = useState(demoOnlyMode ? 'demo' : '');
  const [profile, setProfile] = useState(demoOnlyMode ? demoEmployee : null);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [loginError, setLoginError] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const [loadingProfile, setLoadingProfile] = useState(false);
  const [section, setSection] = useState('Overview');
  const [notifications, setNotifications] = useState([]);
  const [notificationOpen, setNotificationOpen] = useState(false);
  const [data, setData] = useState(demoOnlyMode ? demoInitialData : null);
  const [expenses, setExpenses] = useState(demoOnlyMode ? demoInitialExpenses : []);
  const [employees, setEmployees] = useState(demoOnlyMode ? demoEmployees : []);
  const [employeeSearch, setEmployeeSearch] = useState('');
  const expensesRef = useRef(expenses);
  const employeesRef = useRef(employees);
  const profileRef = useRef(profile);
  expensesRef.current = expenses;
  employeesRef.current = employees;
  profileRef.current = profile;
  const [ledger, setLedger] = useState(demoOnlyMode ? demoLedgerData : []);
  const [report, setReport] = useState(demoOnlyMode ? demoReport : {});
  const [query, setQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [showExpense, setShowExpense] = useState(false);
  const [showInvite, setShowInvite] = useState(false);
  const [actionModal, setActionModal] = useState(null);
  const [activationLink, setActivationLink] = useState('');
  const [resetSent, setResetSent] = useState(false);

  const call = useCallback(
    async (path, options = {}) => {
      if (demoMode) {
        const method = (options.method || 'GET').toUpperCase();
        let body = {};
        if (typeof options.body === 'string') {
          try {
            body = JSON.parse(options.body);
          } catch { }
        }
        if (path === '/api/v1/me') return demoManager;
        if (path === '/api/v1/dashboard')
          return {
            expense_count: expensesRef.current.length,
            total_requested: expensesRef.current.reduce((sum, row) => sum + Number(row.amount || 0), 0),
            total_refunded: expensesRef.current.reduce((sum, row) => sum + Number(row.refunded_amount || 0), 0),
            by_category: { Electricity: 4500, 'Office Supplies': 1250 },
            by_status: { pending_manager: expensesRef.current.filter((row) => row.status === 'pending_manager').length },
            recent: expensesRef.current.slice(0, 8),
          };
        if (path === '/api/v1/expenses' && method === 'GET') return expensesRef.current;
        if (path === '/api/v1/expenses' && method === 'POST') {
          const created = {
            id: 'demo-expense-' + Date.now(),
            employee_id: 'demo-employee',
            employee_name: 'Sam Lee',
            supervisor_id: 'demo-supervisor',
            manager_id: demoManager.id,
            category: String(body.category || 'Other'),
            description: String(body.description || 'Sample request'),
            amount: Number(body.amount || 0),
            approved_amount: null,
            refunded_amount: 0,
            expense_date: String(body.expense_date || demoDate),
            supplier_name: body.supplier_name ? String(body.supplier_name) : undefined,
            status: 'pending_manager',
            payment_status: 'pending',
          };
          setExpenses((rows) => [created, ...rows]);
          return created;
        }
        if (path === '/api/v1/notifications') return [];
        if (path === '/api/v1/employees' && method === 'GET') return employeesRef.current;
        if (path === '/api/v1/ledger') return demoLedgerData;
        if (path === '/api/v1/reports/summary') return demoReport;
        if (path === '/api/v1/employees/invite') return { activation_link: '/account-setup?demo=true' };
        if (path.includes('/reset-link')) return { action_link: '/account-setup?demo=true' };
        if (path.includes('/documents')) return method === 'GET' ? [{ id: 'demo-doc', file_name: 'sample-bill.pdf', content_type: 'application/pdf', signed_url: '/expenses' }] : {};
        if (path.includes('/invoice')) return { signed_url: '/expenses' };
        if (path.includes('/notifications/') && method === 'POST') return {};
        const parts = path.split('/');
        if (parts[3] === 'expenses' && parts[4]) {
          const id = parts[4],
            action = parts[5];
          if (method === 'POST') {
            setExpenses((rows) =>
              rows.map((row) => {
                if (row.id !== id) return row;
                if (action === 'manager-decision')
                  return {
                    ...row,
                    status: body.decision === 'approve' ? 'approved' : 'rejected',
                    approved_amount: typeof body.approved_amount === 'number' ? body.approved_amount : row.approved_amount,
                    rejection_reason: typeof body.reason === 'string' ? body.reason : row.rejection_reason,
                  };
                if (action === 'supervisor-approve') return { ...row, status: 'pending_manager' };
                if (action === 'supervisor-reject') return { ...row, status: 'rejected', rejection_reason: String(body.reason || 'Sample rejection') };
                if (action === 'hold') return { ...row, status: 'on_hold', information_request: String(body.question || 'Sample information request') };
                if (action === 'information') return { ...row, status: 'pending_manager' };
                if (action === 'refund') return { ...row, status: 'refunded', refunded_amount: Number(body.refunded_amount || row.refunded_amount) };
                return row;
              })
            );
            return {};
          }
        }
        if (parts[3] === 'employees' && parts[4] && method === 'PATCH') {
          setEmployees((rows) => rows.map((person) => (person.id === parts[4] ? { ...person, ...body } : person)));
          return {};
        }
        if (path.includes('/supervisor-limits/')) return {};
        return {};
      }
      const response = await fetch(`${api}${path}`, {
        ...options,
        headers: {
          Authorization: `Bearer ${token}`,
          ...(options.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
          ...(options.headers || {}),
        },
      });
      if (!response.ok) {
        let message = 'Request failed.';
        try {
          const payload = await response.json();
          message = payload.detail || message;
        } catch { }
        throw new ApiError(message, response.status);
      }
      return response.status === 204 ? null : response.json();
    },
    [token, demoMode]
  );

  const load = useCallback(async () => {
    if (!token || demoMode) return;
    setLoadingProfile(true);
    try {
      const [me, dash, all, notices] = await Promise.all([
        call('/api/v1/me'),
        call('/api/v1/dashboard'),
        call('/api/v1/expenses'),
        call('/api/v1/notifications'),
      ]);
      setProfile(me);
      setData(dash);
      setExpenses(all);
      setNotifications(notices);
      if (me.role === 'manager' || me.role === 'admin') {
        const [people, book, summary] = await Promise.all([call('/api/v1/employees'), call('/api/v1/ledger'), call('/api/v1/reports/summary')]);
        setEmployees(people);
        setLedger(book);
        setReport(summary);
      } else if (me.role === 'supervisor') {
        setEmployees(await call('/api/v1/employees'));
      }
      setLoginError('');
      setError('');
    } catch (e) {
      const apiErr = e instanceof ApiError ? e : null;
      const rawMessage = e instanceof Error ? e.message : 'Could not load workspace.';
      const message = rawMessage === 'Failed to fetch' ? `Could not reach the expense API (${api || 'same-origin'}). Verify the backend server is running.` : rawMessage;
      if (!profileRef.current) {
        if (apiErr?.status === 401 || apiErr?.status === 403) {
          await supabase().auth.signOut().catch(() => { });
        }
        setLoginError(message);
      } else {
        setError(message);
      }
    } finally {
      setLoadingProfile(false);
    }
  }, [token, demoMode, call]);

  useEffect(() => {
    if (window.location.hostname === 'expenses.costaffglobal.com') {
      setMarketingUrl('https://costaffglobal.com');
    }
    if (!authConfigured) {
      setLoginError('Set the Supabase URL and anon key in frontend/.env.local, then restart the app.');
      return;
    }
    supabase()
      .auth.getSession()
      .then(({ data }) => {
        if (data.session) setToken(data.session.access_token);
      });
    const {
      data: { subscription },
    } = supabase().auth.onAuthStateChange((_event, session) => {
      setToken(session?.access_token || '');
      if (!session) {
        setProfile(null);
        setNotifications([]);
        setNotificationOpen(false);
        setSection('Overview');
        setData(null);
        setExpenses([]);
        setEmployees([]);
        setLedger([]);
        setReport({});
        setError('');
        setNotice('');
        setActivationLink('');
        setActionModal(null);
      }
    });
    return () => subscription.unsubscribe();
  }, []);

  useEffect(() => {
    if (token) void load();
  }, [token, load]);

  useEffect(() => {
    if (!token || demoMode) return;
    const timer = setInterval(async () => {
      try {
        setNotifications(await call('/api/v1/notifications'));
      } catch { }
    }, 12000);
    return () => clearInterval(timer);
  }, [token, demoMode, call]);

  function enterDemo() {
    setDemoMode(true);
    setToken('demo');
    setProfile(demoEmployee);
    setData(demoInitialData);
    setExpenses(demoInitialExpenses);
    setEmployees(demoEmployees);
    setLedger(demoLedgerData);
    setReport(demoReport);
    setNotifications([]);
    setSection('Overview');
    setLoginError('');
    setError('');
  }
  function exitDemo() {
    window.location.assign(marketingUrl);
  }

  async function requestPasswordReset() {
    const workEmail = email.trim();
    if (!workEmail) {
      setLoginError('Enter your work email, then choose Forgot password.');
      return;
    }
    setBusy(true);
    setLoginError('');
    try {
      const response = await fetch(`${api}/api/v1/auth/password-reset-request`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: workEmail }),
      });
      if (!response.ok) {
        let message = 'Could not send a password reset email.';
        try {
          const payload = await response.json();
          message = payload.detail || message;
        } catch { }
        throw new Error(message);
      }
      setResetSent(true);
    } catch (resetError) {
      setLoginError(resetError instanceof Error ? resetError.message : 'Could not send a password reset email.');
    } finally {
      setBusy(false);
    }
  }

  async function signIn(e) {
    e.preventDefault();
    if (!authConfigured) {
      setLoginError('Configure Supabase in frontend/.env.local before signing in.');
      return;
    }
    setBusy(true);
    setLoginError('');
    try {
      const { error } = await supabase().auth.signInWithPassword({ email: email.trim(), password });
      if (error) setLoginError(error.message);
    } catch (signInError) {
      setLoginError(signInError instanceof Error ? `Could not reach sign-in service: ${signInError.message}` : 'Could not reach sign-in service. Please try again.');
    } finally {
      setBusy(false);
    }
  }

  async function act(work, success, refresh = true) {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await work();
      setNotice(success);
      if (refresh && !demoMode) await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Action failed.');
    } finally {
      setBusy(false);
    }
  }

  async function markRead(item) {
    if (item.is_read) return;
    await act(() => call(`/api/v1/notifications/${item.notification_id}/read`, { method: 'POST' }), '');
  }

  async function submitExpense(e) {
    e.preventDefault();
    const form = e.currentTarget;
    const values = new FormData(form);
    await act(async () => {
      const created = await call('/api/v1/expenses', {
        method: 'POST',
        body: JSON.stringify({
          category: values.get('category'),
          description: values.get('description'),
          amount: Number(values.get('amount')),
          expense_date: values.get('expense_date'),
          supplier_name: values.get('supplier_name') || null,
        }),
      });
      setShowExpense(false);
      form.reset();
      const file = values.get('file');
      if (file?.size) {
        const upload = new FormData();
        upload.append('file', file);
        try {
          await call(`/api/v1/expenses/${created.id}/documents`, { method: 'POST', body: upload });
        } catch {
          await load();
          throw new Error(`Expense ${created.id.slice(0, 8)} was submitted, but the bill upload failed. Open the request and retry the upload.`);
        }
      }
    }, 'Expense submitted to your supervisor.');
  }

  async function submitInvite(e) {
    e.preventDefault();
    const form = e.currentTarget;
    const v = new FormData(form);
    const inviteRole = v.get('role');
    const selectedManager = v.get('manager_id');

    if (inviteRole !== 'manager' && !selectedManager) {
      setError('Please select an active Manager for this Employee or Supervisor.');
      return;
    }

    await act(async () => {
      const created = await call('/api/v1/employees/invite', {
        method: 'POST',
        body: JSON.stringify({
          email: v.get('email'),
          full_name: v.get('full_name'),
          role: v.get('role'),
          department: v.get('department') || null,
          supervisor_id: v.get('supervisor_id') || null,
          manager_id: v.get('manager_id') || null,
          date_of_joining: v.get('date_of_joining') || null,
        }),
      });
      setEmployees((current) => [
        ...current,
        {
          id: created.id,
          employee_code: created.employee_code,
          date_of_joining: created.date_of_joining,
          onboarded_at: created.onboarded_at,
          full_name: created.full_name,
          email: created.email,
          role: created.role,
          department: created.department || undefined,
          supervisor_id: created.supervisor_id || undefined,
          manager_id: created.manager_id || undefined,
          is_active: created.is_active,
        },
      ]);
      setActivationLink(created.activation_link || '');
      setShowInvite(false);
      form.reset();
    }, 'Account created. Share its setup link securely with the employee.', false);
  }

  async function endpoint(path, body, success) {
    await act(() => call(path, { method: 'POST', body: JSON.stringify(body) }), success);
  }

  async function submitActionModal(e) {
    e.preventDefault();
    if (!actionModal) return;
    const v = new FormData(e.currentTarget);
    const modal = actionModal;
    setActionModal(null);

    if (modal.kind === 'supervisor-approve') {
      await endpoint(
        `/api/v1/expenses/${modal.row.id}/supervisor-approve`,
        { remarks: String(v.get('remarks') || '').trim() || null },
        'Approved by supervisor and sent to the manager for final approval.'
      );
      return;
    }
    if (modal.kind === 'supervisor-reject') {
      await endpoint(`/api/v1/expenses/${modal.row.id}/supervisor-reject`, { reason: String(v.get('reason') || '').trim() }, 'Expense rejected.');
      return;
    }
    if (modal.kind === 'manager-approve') {
      await endpoint(
        `/api/v1/expenses/${modal.row.id}/manager-decision`,
        { decision: 'approve', approved_amount: Number(v.get('approved_amount')), reason: null, remarks: String(v.get('remarks') || '').trim() || null },
        'Expense approved.'
      );
      return;
    }
    if (modal.kind === 'manager-reject') {
      await endpoint(
        `/api/v1/expenses/${modal.row.id}/manager-decision`,
        { decision: 'reject', approved_amount: null, reason: String(v.get('reason') || '').trim(), remarks: null },
        'Expense rejected.'
      );
      return;
    }
    if (modal.kind === 'hold') {
      await endpoint(`/api/v1/expenses/${modal.row.id}/hold`, { question: String(v.get('question') || '').trim() }, 'Request placed on hold.');
      return;
    }
    if (modal.kind === 'provide-info') {
      await endpoint(`/api/v1/expenses/${modal.row.id}/information`, { response: String(v.get('response') || '').trim() }, 'Information sent for review.');
      return;
    }
    if (modal.kind === 'manager-refund') {
      await endpoint(
        `/api/v1/expenses/${modal.row.id}/refund`,
        {
          refunded_amount: Number(v.get('refunded_amount')),
          refund_reference: String(v.get('refund_reference') || '').trim(),
          refund_date: String(v.get('refund_date') || new Date().toISOString().slice(0, 10)),
        },
        'Refund recorded.'
      );
      return;
    }
    if (modal.kind === 'set-limit') {
      const limitValue = Number(v.get('approval_limit'));
      if (!Number.isFinite(limitValue) || limitValue < 0) {
        setError('Enter a valid non-negative approval limit.');
        return;
      }
      await act(
        () => call(`/api/v1/supervisor-limits/${modal.person.id}`, { method: 'PUT', body: JSON.stringify({ approval_limit: limitValue }) }),
        'Supervisor limit updated.'
      );
    }
    if (modal.kind === 'manager-edit-decision') {
      const decision = String(v.get('decision') || '').trim();
      const approvedAmount = Number(v.get('approved_amount'));
      const reason = String(v.get('reason') || '').trim();
      const remarks = String(v.get('remarks') || '').trim() || null;
      if (!decision) {
        setError('Select a decision.');
        return;
      }
      if (decision === 'reject' && !reason) {
        setError('A rejection reason is required.');
        return;
      }
      if (decision === 'approve' && (!Number.isFinite(approvedAmount) || approvedAmount <= 0)) {
        setError('Enter a valid approved amount.');
        return;
      }
      await act(
        () => call(`/api/v1/expenses/${modal.row.id}/manager-decision`, { method: 'PUT', body: JSON.stringify({ decision, approved_amount: decision === 'approve' ? approvedAmount : null, reason: reason || null, remarks }) }),
        'Decision updated.'
      );
    }
  }

  async function invoice(row) {
    await act(async () => {
      const result = await call(`/api/v1/expenses/${row.id}/invoice`, { method: 'POST' });
      window.open(result.signed_url, '_blank', 'noopener,noreferrer');
    }, 'Invoice generated.');
  }

  async function viewDocuments(row) {
    await act(async () => {
      const docs = await call(`/api/v1/expenses/${row.id}/documents`);
      if (!docs.length) throw new Error('No supporting documents were uploaded.');
      if (docs.length === 1 && docs[0].signed_url) {
        window.open(docs[0].signed_url, '_blank', 'noopener,noreferrer');
        return;
      }
      setActionModal({ kind: 'documents', row, docs });
    }, '');
  }

  function uploadBill(row) {
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = 'application/pdf,image/jpeg,image/png';
    input.onchange = () => {
      const file = input.files?.[0];
      if (!file) return;
      const form = new FormData();
      form.append('file', file);
      void act(() => call(`/api/v1/expenses/${row.id}/documents`, { method: 'POST', body: form }), 'Bill uploaded to the private expense record.');
    };
    input.click();
  }

  async function updateProfile(person, body) {
    await act(() => call(`/api/v1/employees/${person.id}`, { method: 'PATCH', body: JSON.stringify(body) }), 'Employee account updated.');
  }

  async function resetCredentials(person) {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const result = await call(`/api/v1/employees/${person.id}/reset-link`, { method: 'POST' });
      setActivationLink(result.action_link);
      setNotice(`A secure reset link was generated for ${person.full_name}. Share it privately.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not generate reset link.');
    } finally {
      setBusy(false);
    }
  }

  async function exportFile(format) {
    if (demoMode) {
      const content = 'Category,Amount\nElectricity,4500\nOffice Supplies,1250\n';
      const url = URL.createObjectURL(new Blob([content], { type: 'text/csv' }));
      const link = document.createElement('a');
      link.href = url;
      link.download = 'expense-demo-report.csv';
      link.click();
      URL.revokeObjectURL(url);
      setNotice('Demo report downloaded.');
      return;
    }
    await act(async () => {
      const response = await fetch(`${api}/api/v1/reports/export?format=${format}`, { headers: { Authorization: `Bearer ${token}` } });
      if (!response.ok) throw new Error('Report export failed.');
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `expense-report.${format}`;
      a.click();
      URL.revokeObjectURL(url);
    }, 'Report downloaded.');
  }

  const visible = useMemo(
    () =>
      expenses.filter(
        (x) =>
          (!statusFilter || x.status === statusFilter) &&
          (!query || `${x.category} ${x.description} ${x.supplier_name || ''} ${x.employee_name || ''}`.toLowerCase().includes(query.toLowerCase()))
      ),
    [expenses, statusFilter, query]
  );

  if (!profile)
    return (
      <main className="auth-page">
        <section className="auth-intro">
          <a className="auth-logo" href={marketingUrl} aria-label="CoStaff Global home">
            <img src="/costaff-logo.png" alt="CoStaff Global" />
          </a>
          <div className="auth-message">
            <span className="auth-eyebrow"><i />PRIVATE TEAM WORKSPACE</span>
            <h2>Every expense.<br /><em>Clear ownership.</em></h2>
            <p>A considered, accountable way to submit, review, and reconcile company expenses.</p>
            <ul>
              <li><b>01</b><span>Know who owns the next step</span></li>
              <li><b>02</b><span>Keep decisions and records together</span></li>
              <li><b>03</b><span>See reimbursement status clearly</span></li>
            </ul>
          </div>
          <span className="auth-footnote">CoStaff Global <i /> Secure access for your team</span>
        </section>
        <section className="auth-main">
          <div className="login-card login-card-auth">
            <a className="back-home" href={marketingUrl}>Back to home</a>
            <span className="auth-form-eyebrow">WELCOME BACK</span>
            <h1>Sign in to your workspace</h1>
            <p>Use your work email and password to continue.</p>
            <form onSubmit={signIn}>
              <label>
                Work email
                <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoComplete="username" />
              </label>
              <label>
                Password
                <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required autoComplete="current-password" />
              </label>
              {(loginError || error) && <div className="error">{loginError || error}</div>}
              <button disabled={busy || loadingProfile}>{busy ? 'Signing in...' : 'Sign in'}</button>
            </form>
            {token && !demoMode && (
              <button type="button" className="demo-access" disabled={busy || loadingProfile} onClick={() => void load()}>
                Retry workspace connection
              </button>
            )}
            <button type="button" className="demo-access" disabled={busy || !email.trim()} onClick={() => void requestPasswordReset()}>
              Forgot password?
            </button>
            {resetSent && <p className="demo-note" role="status">If an account exists for this email, a secure password reset link has been sent.</p>}
            {demoEnabled && (
              <div className="demo-box">
                <button type="button" className="demo-access" onClick={enterDemo}>Explore demo workspace</button>
                <p className="demo-note">Sample data only. Demo changes stay in this browser.</p>
              </div>
            )}
            <div className="auth-privacy"><span aria-hidden="true">🔔</span> Your information is kept secure.</div>
          </div>
        </section>
      </main>
    );

  const unread = notifications.filter((n) => !n.is_read).length;
  const nav = ['Overview', 'Expense requests', ...(profile.role === 'employee' || profile.role === 'admin' ? [] : ['Approvals']), ...(profile.role === 'manager' || profile.role === 'admin' ? ['People', 'Ledger', 'Reports'] : [])];
  const canSubmit = profile.role === 'employee' || profile.role === 'supervisor' || profile.role === 'manager';

  const reportCategoryColors = ['#42998F', '#8874B8', '#D77E70', '#C99B43', '#638FC4', '#B77D9C', '#829C65', '#9B83AC'];
  const reportCategoryEntries = Object.entries(report.by_category || {})
    .map(([name, amount]) => ({ name, amount: Number(amount) }))
    .filter((item) => Number.isFinite(item.amount) && item.amount > 0);
  const reportCategoryTotal = reportCategoryEntries.reduce((sum, item) => sum + item.amount, 0);
  let reportChartPosition = 0;
  const reportChartSegments = reportCategoryEntries.map((item, index) => {
    const start = reportChartPosition;
    reportChartPosition += (item.amount / Math.max(1, reportCategoryTotal)) * 100;
    return { ...item, color: reportCategoryColors[index % reportCategoryColors.length], start, end: reportChartPosition, percent: (item.amount / Math.max(1, reportCategoryTotal)) * 100 };
  });
  const reportPieGradient = reportChartSegments.length
    ? `conic-gradient(${reportChartSegments.map((item) => `${item.color} ${item.start}% ${item.end}%`).join(', ')})`
    : '#e9edf3';

  return (
    <main className="shell">
      <aside className="sidebar">
        <div className="brand">
          <img src="/costaff-logo.png" alt="CoStaff Global" />
        </div>
        <div className="workspace">EXPENSE WORKSPACE</div>
        <nav>
          {nav.map((item) => (
            <button key={item} className={section === item ? 'selected' : ''} onClick={() => setSection(item)}>
              {item}
            </button>
          ))}
        </nav>
        <button className="signout" onClick={() => (demoMode ? exitDemo() : void supabase().auth.signOut())}>
          {demoMode ? 'Exit demo' : 'Sign out'}
        </button>
      </aside>
      <section className="main">
        {demoMode && <div className="demo-banner">Demo mode - Sample data</div>}
        <header>
          <div>
            <small>{profile.role.toUpperCase()} DASHBOARD</small>
            <h1>{section === 'Overview' ? `Welcome, ${profile.full_name.split(' ')[0]}` : section}</h1>
          </div>
          <div className="notice-wrap">
            <button className="bell" aria-label="Notifications" onClick={() => setNotificationOpen(!notificationOpen)}>
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M18 9a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9M10 21h4" />
              </svg>
              <i>{unread || ''}</i>
            </button>
            {notificationOpen && (
              <div className="notice-panel">
                <div className="panel-title">
                  Notifications <span>{unread} unread</span>
                </div>
                {notifications.length ? (
                  notifications.map((n) => (
                    <button className={`notice ${n.is_read ? 'read' : ''}`} key={n.notification_id} onClick={() => void markRead(n)}>
                      <b>{n.notification_title}</b>
                      <span>{n.notification_message}</span>
                      <small>{new Date(n.created_at).toLocaleString()}</small>
                    </button>
                  ))
                ) : (
                  <p className="empty">You're all caught up.</p>
                )}
              </div>
            )}
          </div>
        </header>
        {demoMode && profile.role === 'employee' && section === 'Overview' && (
          <section className="employee-hero">
            <div className="hero-copy">
              <span className="hero-eyebrow">
                <i />
                PERSONAL WORKSPACE
              </span>
              <h2>
                Every expense,
                <br />
                under control.
              </h2>
              <p>Submit a claim in moments. Track each step from submission to reimbursement.</p>
              <button className="primary" onClick={() => setShowExpense(true)}>
                Add an expense <span aria-hidden="true">+</span>
              </button>
            </div>
            <div className="hero-visual" aria-hidden="true">
              <div className="hero-ring" />
              <div className="hero-claim">
                <span className="hero-claim-label">LATEST CLAIM</span>
                <strong>\u20B9 2,800</strong>
                <span className="hero-status">
                  <i />
                  Awaiting review
                </span>
              </div>
              <span className="hero-chip">-“ Receipt ready</span>
            </div>
          </section>
        )}
        <div className="privacy">
       <span aria-hidden="true">🔔</span> Notifications are in-app only. Invoice details stay on the expense record.
        </div>
        {error && <div className="error banner">{error}</div>}
        {notice && (
          <div className="success banner">
            {notice}
            {activationLink && (
              <div className="activation">
                <a href={activationLink} target="_blank" rel="noreferrer">
                  Open secure account link
                </a>
                <button onClick={() => void navigator.clipboard.writeText(activationLink)}>Copy link</button>
                <button onClick={() => setActivationLink('')}>Dismiss</button>
              </div>
            )}
          </div>
        )}
        {section === 'Overview' && (
          <>
            <div className="cards">
              <article>
                <small>EXPENSE REQUESTS</small>
                <strong>{data?.expense_count ?? 0}</strong>
                <span>Visible to your role</span>
              </article>
              <article>
                <small>TOTAL REQUESTED</small>
                <strong>{'\u20B9 '}{Number(data?.total_requested || 0).toLocaleString('en-IN')}</strong>
                <span>Across visible expenses</span>
              </article>
              <article>
                <small>REFUNDED</small>
                <strong>{'\u20B9 '}{Number(data?.total_refunded || 0).toLocaleString('en-IN')}</strong>
                <span>Recorded reimbursements</span>
              </article>
              <article>
                <small>UNREAD UPDATES</small>
                <strong>{unread}</strong>
                <span>Internal notifications</span>
              </article>
            </div>
            {profile.role === 'admin' && (
              <div className="panel">
                <div className="section-heading">
                  <div>
                    <h2>Company overview</h2>
                    <p>Team, expense status and approved amounts.</p>
                  </div>
                </div>

                <h3>Team overview</h3>
                <div className="cards">
                  {[
                    ['EMPLOYEES', data?.people_counts?.employees],
                    ['SUPERVISORS', data?.people_counts?.supervisors],
                    ['MANAGERS', data?.people_counts?.managers],
                    ['ADMINS', data?.people_counts?.admins]
                  ].map(([label, value]) => (
                    <article key={label}>
                      <small>{label}</small>
                      <strong>{value ?? 0}</strong>
                      <span>Active accounts</span>
                    </article>
                  ))}
                </div>

                <h3>Expense status</h3>
                <div className="cards">
                  {[
                    ['SUBMITTED', data?.expense_status_counts?.submitted],
                    ['PENDING', data?.expense_status_counts?.pending],
                    ['APPROVED', data?.expense_status_counts?.approved],
                    ['REJECTED', data?.expense_status_counts?.rejected],
                    ['ON HOLD', data?.expense_status_counts?.on_hold],
		    ['REFUNDED', data?.expense_status_counts?.refunded]
                  ].map(([label, value]) => (
                    <article key={label}>
                      <small>{label}</small>
                      <strong>{value ?? 0}</strong>
                      <span>Expense requests</span>
                    </article>
                  ))}
                </div>

                <h3>Financial overview</h3>
                <div className="cards">
                  <article>
                    <small>TOTAL APPROVED</small>
                    <strong>{'\u20B9 '}{Number(data?.total_approved || 0).toLocaleString('en-IN')}</strong>
                    <span>Approved expense amounts</span>
                  </article>
                  <article>
                    <small>TOTAL REFUNDED</small>
                    <strong>{'\u20B9 '}{Number(data?.total_refunded || 0).toLocaleString('en-IN')}</strong>
                    <span>Amounts already refunded</span>
                  </article>
                  <article>
                    <small>TOTAL OUTSTANDING</small>
                    <strong>{'\u20B9 '}{Number(data?.total_outstanding || 0).toLocaleString('en-IN')}</strong>
                    <span>Approved but not yet refunded</span>
                  </article>
                </div>
              </div>
            )}
            <div className="panel">
              <div className="section-heading">
                <div>
                  <h2>Recent expenses</h2>
                  <p>Latest requests in your reporting scope.</p>
                </div>
                <button className="primary" onClick={() => (canSubmit ? setShowExpense(true) : setSection('Expense requests'))}>
                  {canSubmit ? 'New expense' : 'View requests'}
                </button>
              </div>
              <ExpenseTable
                rows={data?.recent || []}
                action={profile.role === 'employee' ? (row) => setActionModal({ kind: 'provide-info', row }) : undefined}
                actionStatuses={['on_hold']}
                documents={viewDocuments}
                upload={profile.role === 'employee' ? uploadBill : undefined}
              />
            </div>
          </>
        )}
        {section === 'Expense requests' && (
          <div className="panel">
            <div className="section-heading">
              <div>
                <h2>Expense requests</h2>
                <p>Search and filter the expenses you are authorized to see.</p>
              </div>
              {canSubmit && (
                <button className="primary" onClick={() => setShowExpense(true)}>
                  New expense
                </button>
              )}
            </div>
            <div className="filters">
              <input placeholder="Search category, description, supplier" value={query} onChange={(e) => setQuery(e.target.value)} />
              <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
                <option value="">All statuses</option>
                {['pending_supervisor', 'pending_manager', 'approved', 'rejected', 'on_hold', 'refunded'].map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
            </div>
            <ExpenseTable
              rows={visible}
              action={profile.role === 'employee' ? (row) => setActionModal({ kind: 'provide-info', row }) : undefined}
              actionStatuses={['on_hold']}
              invoice={invoice}
              documents={viewDocuments}
              upload={profile.role === 'employee' || profile.role === 'supervisor' ? uploadBill : undefined}
              editDecision={profile.role === 'manager' ? (row) => setActionModal({ kind: 'manager-edit-decision', row }) : undefined}
              editDecisionStatuses={['approved', 'rejected', 'refunded']}
              currentUserRole={profile.role}
              currentUserId={profile.id}
            />
          </div>
        )}
        {section === 'Approvals' && (
          <div className="panel">
            <div className="section-heading">
              <div>
                <h2>Approval queue</h2>
                <p>Requests waiting for your decision.</p>
              </div>
            </div>
            <ExpenseTable
              rows={expenses.filter((x) =>
                profile.role === 'supervisor'
                  ? x.status === 'pending_supervisor'
                  : x.status === 'pending_manager' || x.status === 'approved' || (x.status === 'refunded' && Number(x.refunded_amount) < Number(x.approved_amount || 0))
              )}
              supervisorLimit={profile.approval_limit ?? 0}
              action={(row) =>
                profile.role === 'supervisor'
                  ? setActionModal({ kind: 'supervisor-approve', row })
                  : row.status === 'pending_manager'
                    ? setActionModal({ kind: 'manager-approve', row })
                    : setActionModal({ kind: 'manager-refund', row })
              }
              actionStatuses={profile.role === 'supervisor' ? ['pending_supervisor'] : ['pending_manager', 'approved', 'refunded']}
              secondary={(row) => setActionModal({ kind: profile.role === 'supervisor' ? 'supervisor-reject' : 'manager-reject', row })}
              hold={(row) => setActionModal({ kind: 'hold', row })}
              invoice={invoice}
              documents={viewDocuments}
              editDecision={profile.role === 'manager' ? (row) => setActionModal({ kind: 'manager-edit-decision', row }) : undefined}
              editDecisionStatuses={['approved', 'rejected', 'refunded']}
              currentUserRole={profile.role}
              currentUserId={profile.id}
            />
          </div>
        )}
        {section === 'People' && (profile.role === 'manager' || profile.role === 'admin') && (
          <div className="panel">
            <div className="section-heading">
              <div>
                <h2>People and reporting</h2>
                <p>Search employees, review onboarding details and manage reporting assignments.</p>
              </div>
              {profile.role === 'admin' && (
                <button className="primary" onClick={() => setShowInvite(true)}>
                  Add employee
                </button>
              )}
            </div>
            <label className="search-field">
              Search employees
              <input value={employeeSearch} onChange={(e) => setEmployeeSearch(e.target.value)} placeholder="Search by employee ID, name, email, role or department" />
            </label>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Employee ID</th>
                    <th>Name</th>
                    <th>Email</th>
                    <th>Role</th>
                    <th>Supervisor</th>
                    <th>Manager</th>
                    <th>Department</th>
                    <th>Date joined</th>
                    <th>Onboarded</th>
		    <th>Expense Requests</th>
                    <th>Status</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {employees.filter((p) => {
                    const term = employeeSearch.trim().toLowerCase();
                    return !term || [p.employee_code, p.full_name, p.email, p.role, p.department].some((value) => String(value || '').toLowerCase().includes(term));
                  }).map((p) => (
                    <tr key={p.id}>
                      <td>{p.employee_code || '-'}</td>
                      <td>{p.full_name}</td>
                      <td>{p.email}</td>
                      <td>
                        {p.role}
                        {p.role === 'supervisor' && <small className="subline">Limit: {money(p.approval_limit ?? 0)}</small>}
                      </td>
                      <td>
                        {profile.role === 'admin' ? (
                          <select aria-label="Supervisor" value={p.supervisor_id || ''} onChange={(e) => void updateProfile(p, { supervisor_id: e.target.value || null })}>
                            <option value="">Unassigned</option>
                            {employees
                              .filter((s) => s.role === 'supervisor' && s.is_active && s.id !== p.id)
                              .map((s) => (
                                <option key={s.id} value={s.id}>
                                  {s.full_name}
                                </option>
                              ))}
                          </select>
                        ) : (
                          employees.find((s) => s.id === p.supervisor_id)?.full_name || 'Unassigned'
                        )}
                      </td>
                      <td>
                        {profile.role === 'admin' ? (
                          <select aria-label="Manager" value={p.manager_id || ''} onChange={(e) => void updateProfile(p, { manager_id: e.target.value || null })}>
                            <option value="">Unassigned</option>
                            {employees
                              .filter((m) => m.role === 'manager' && m.is_active)
                              .map((m) => (
                                <option key={m.id} value={m.id}>
                                  {m.full_name}
                                </option>
                              ))}
                          </select>
                        ) : (
                          employees.find((m) => m.id === p.manager_id)?.full_name || 'Unassigned'
                        )}
                      </td>
                      <td>{p.department || '-'}</td>
                      <td>{p.date_of_joining ? new Date(`${p.date_of_joining}T00:00:00`).toLocaleDateString() : '-'}</td>
                      <td>{p.onboarded_at ? new Date(p.onboarded_at).toLocaleString() : '-'}</td>
		      <td>{p.expense_request_count ?? 0}</td>
                      <td>{p.is_active ? 'Active' : 'Inactive'}</td>
                      <td className="actions">
                        {profile.role === 'admin' && p.role !== 'admin' && (
                          <>
                            {p.role === 'supervisor' && <button onClick={() => setActionModal({ kind: 'set-limit', person: p })}>Set limit</button>}
                            <button onClick={() => void updateProfile(p, { is_active: !p.is_active })}>{p.is_active ? 'Deactivate' : 'Reactivate'}</button>
                            <button onClick={() => void resetCredentials(p)}>Reset login</button>
                            {p.role === 'employee' && <button onClick={() => void updateProfile(p, { role: 'supervisor' })}>Promote</button>}
                          </>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
        {section === 'Ledger' && (profile.role === 'manager' || profile.role === 'admin') && (
          <div className="panel">
            <div className="section-heading">
              <div>
                <h2>Financial ledger</h2>
                <p>Recorded financial transactions across the organization.</p>
              </div>
            </div>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Date</th>
                    <th>Employee</th>
                    <th>Category</th>
                    <th>Type</th>
                    <th>Requested</th>
                    <th>Approved</th>
                    <th>Refunded</th>
                    <th>Reference</th>
                  </tr>
                </thead>
                <tbody>
                  {ledger.map((r, i) => (
                    <tr key={String(r.transaction_id || i)}>
                      <td>{String(r.transaction_date || '').slice(0, 10)}</td>
                      <td>{String(r.employee_name || '')}</td>
                      <td>{String(r.expense_type || '')}</td>
                      <td>{String(r.transaction_type || '')}</td>
                      <td>{money(r.requested_amount)}</td>
                      <td>{money(r.approved_amount)}</td>
                      <td>{money(r.refunded_amount)}</td>
                      <td>{String(r.payment_reference || '-')}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
        {section === 'Reports' && (profile.role === 'manager' || profile.role === 'admin') && (
          <div className="panel">
            <div className="section-heading">
              <div>
                <h2>Reports and analytics</h2>
                <p>Expense totals by category and status.</p>
              </div>
              <div className="export-buttons">
                {['csv', 'xlsx', 'pdf'].map((x) => (
                  <button key={x} onClick={() => void exportFile(x)}>
                    {x.toUpperCase()}
                  </button>
                ))}
              </div>
            </div>
            <p>
              Pending approvals: <strong>{String(report.pending_approvals || 0)}</strong>
            </p>
            <div className="report-chart-card">
              <div className="report-chart-heading">
                <div>
                  <h3>Expense breakdown</h3>
                  <p>See how spending is distributed across categories.</p>
                </div>
                <span className="report-category-count">{reportCategoryEntries.length} categories</span>
              </div>
              {reportChartSegments.length > 0 ? (
                <div className="report-chart-layout">
                  <div className="report-donut" style={{ background: reportPieGradient }}>
                    <div className="report-donut-hole">
                      <span>Total expenses</span>
                      <strong>{money(reportCategoryTotal)}</strong>
                    </div>
                  </div>
                  <div className="report-legend">
                    {reportChartSegments.map((item) => (
                      <div className="report-legend-row" key={item.name}>
                        <span className="report-color-dot" style={{ backgroundColor: item.color }} />
                        <div className="report-legend-name">
                          <strong>{item.name}</strong>
                          <small>{item.percent.toFixed(1)}%</small>
                        </div>
                        <b>{money(item.amount)}</b>
                      </div>
                    ))}
                  </div>
                </div>
              ) : (
                <div className="report-empty-state">No category data available yet.</div>
              )}
            </div>
            <h3>By employee</h3>
            <div className="chips">
              {Object.entries((report.by_employee || {})).map(([k, v]) => (
                <span key={k}>
                  {k}: {money(v)}
                </span>
              ))}
            </div>
            <h3>By department</h3>
            <div className="chips">
              {Object.entries((report.by_department || {})).map(([k, v]) => (
                <span key={k}>
                  {k}: {money(v)}
                </span>
              ))}
            </div>
            <h3>Monthly totals</h3>
            <div className="chips">
              {Object.entries((report.by_month || {})).map(([k, v]) => (
                <span key={k}>
                  {k}: {money(v)}
                </span>
              ))}
            </div>
            <p>
              Outstanding reimbursement: <strong>{money(report.outstanding_reimbursements)}</strong>
            </p>
          </div>
        )}
      </section>
      {showExpense && (
        <Modal title="Submit an expense" close={() => setShowExpense(false)}>
          <form className="form-grid" onSubmit={submitExpense}>
            <label>
              Category
              <select name="category" required>
                {categories.map((c) => (
                  <option key={c}>{c}</option>
                ))}
              </select>
            </label>
            <label>
              Amount
              <input name="amount" type="number" step="0.01" min="0.01" required />
            </label>
            <label>
              Expense date
              <input name="expense_date" type="date" required defaultValue={new Date().toISOString().slice(0, 10)} />
            </label>
            <label>
              Supplier
              <input name="supplier_name" maxLength={200} />
            </label>
            <label className="wide">
              Description
              <textarea name="description" minLength={3} maxLength={1000} required />
            </label>
            <label className="wide">
              Bill or invoice (PDF, JPG, PNG)
              <input name="file" type="file" accept="application/pdf,image/jpeg,image/png" />
            </label>
            <div className="wide">
              <button className="primary" disabled={busy}>
                Submit request
              </button>
            </div>
          </form>
        </Modal>
      )}
      {profile.role === 'admin' && showInvite && (
        <Modal title="Add a user" close={() => setShowInvite(false)}>
          <form className="form-grid" onSubmit={submitInvite}>
            <label>
              Full name
              <input name="full_name" minLength={2} required />
            </label>
            <label>
              Work email
              <input name="email" type="email" required />
            </label>
            <label>
              Role
              <select name="role">
                <option value="employee">Employee</option>
                <option value="supervisor">Supervisor</option>
                <option value="manager">Manager</option>
              </select>
            </label>
            <label>
              Department
              <input name="department" />
            </label>
            <label>
              Date of joining
              <input name="date_of_joining" type="date" />
            </label>
            <label>
              Manager
              <select name="manager_id">
                <option value="">Current manager</option>
                {employees
                  .filter((p) => p.role === 'manager' && p.is_active)
                  .map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.full_name}
                    </option>
                  ))}
              </select>
            </label>
            <label className="wide">
              Supervisor
              <select name="supervisor_id">
                <option value="">Unassigned</option>
                {employees
                  .filter((p) => p.role === 'supervisor' && p.is_active)
                  .map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.full_name}
                    </option>
                  ))}
              </select>
            </label>
            <div className="wide">
              <button className="primary" disabled={busy}>
                {busy ? 'Creating account...' : 'Create account'}
              </button>
            </div>
          </form>
        </Modal>
      )}
      {actionModal?.kind === 'supervisor-approve' && (
        <Modal title="Approve and send to manager" close={() => setActionModal(null)}>
          <form className="form-grid" onSubmit={submitActionModal}>
            <p className="wide">
              {actionModal.row.category} · {money(actionModal.row.amount)} ({actionModal.row.employee_name})
            </p>
            <p className="wide">Your approval will be sent to the manager for the final decision.</p>
            <label className="wide">
              Remarks (optional)
              <textarea name="remarks" maxLength={1000} />
            </label>
            <div className="wide">
              <button className="primary" disabled={busy}>Approve and send to manager</button>
            </div>
          </form>
        </Modal>
      )}
      {actionModal?.kind === 'supervisor-reject' && (
        <Modal title="Reject expense" close={() => setActionModal(null)}>
          <form className="form-grid" onSubmit={submitActionModal}>
            <label className="wide">
              Reason for rejection
              <textarea name="reason" minLength={3} maxLength={1000} required />
            </label>
            <div className="wide">
              <button className="primary" disabled={busy}>
                Confirm rejection
              </button>
            </div>
          </form>
        </Modal>
      )}
      {actionModal?.kind === 'manager-approve' && (
        <Modal title="Approve expense" close={() => setActionModal(null)}>
          <form className="form-grid" onSubmit={submitActionModal}>
            <label>
              Approved amount
              <input name="approved_amount" type="number" step="0.01" min="0.01" max={actionModal.row.amount} defaultValue={actionModal.row.amount} required />
            </label>
            <label className="wide">
              Remarks (optional)
              <textarea name="remarks" maxLength={1000} />
            </label>
            <div className="wide">
              <button className="primary" disabled={busy}>
                Approve expense
              </button>
            </div>
          </form>
        </Modal>
      )}
      {actionModal?.kind === 'manager-reject' && (
        <Modal title="Reject expense" close={() => setActionModal(null)}>
          <form className="form-grid" onSubmit={submitActionModal}>
            <label className="wide">
              Reason for rejection
              <textarea name="reason" minLength={3} maxLength={1000} required />
            </label>
            <div className="wide">
              <button className="primary" disabled={busy}>
                Confirm rejection
              </button>
            </div>
          </form>
        </Modal>
      )}
      {actionModal?.kind === 'hold' && (
        <Modal title="Request more information" close={() => setActionModal(null)}>
          <form className="form-grid" onSubmit={submitActionModal}>
            <label className="wide">
              What information is needed?
              <textarea name="question" minLength={3} maxLength={1000} required />
            </label>
            <div className="wide">
              <button className="primary" disabled={busy}>
                Put on hold
              </button>
            </div>
          </form>
        </Modal>
      )}
      {actionModal?.kind === 'provide-info' && (
        <Modal title="Provide requested information" close={() => setActionModal(null)}>
          <form className="form-grid" onSubmit={submitActionModal}>
            {actionModal.row.information_request && (
              <p className="wide hold-reason">
                <strong>Reviewer question:</strong> {actionModal.row.information_request}
              </p>
            )}
            <label className="wide">
              Your response
              <textarea name="response" minLength={2} maxLength={2000} required />
            </label>
            <div className="wide">
              <button className="primary" disabled={busy}>
                Submit response
              </button>
            </div>
          </form>
        </Modal>
      )}
      {actionModal?.kind === 'manager-refund' && (
        <Modal title="Record reimbursement" close={() => setActionModal(null)}>
          <form className="form-grid" onSubmit={submitActionModal}>
            <label>
              Refund amount
              <input
                name="refunded_amount"
                type="number"
                step="0.01"
                min="0.01"
                max={Math.max(0.01, Number(((Number(actionModal.row.approved_amount || actionModal.row.amount) - Number(actionModal.row.refunded_amount || 0)).toFixed(2))))}
                defaultValue={Math.max(0.01, Number(((Number(actionModal.row.approved_amount || actionModal.row.amount) - Number(actionModal.row.refunded_amount || 0)).toFixed(2))))}
                required
              />
            </label>
            <label>
              Refund date
              <input name="refund_date" type="date" defaultValue={new Date().toISOString().slice(0, 10)} required />
            </label>
            <label className="wide">
              Payment reference
              <input name="refund_reference" minLength={2} maxLength={120} required />
            </label>
            <div className="wide">
              <button className="primary" disabled={busy}>
                Record refund
              </button>
            </div>
          </form>
        </Modal>
      )}
      {actionModal?.kind === 'manager-edit-decision' && (
        <Modal title="Edit expense decision" close={() => setActionModal(null)}>
          <form className="form-grid" onSubmit={submitActionModal}>
            <label>
              New decision
              <select name="decision" defaultValue={actionModal.row.status === 'approved' ? 'approve' : 'reject'} required>
                <option value="approve">Approve</option>
                <option value="reject">Reject</option>
              </select>
            </label>
            <label>
              Approved amount
              <input
                name="approved_amount"
                type="number"
                step="0.01"
                min="0.01"
                max={actionModal.row.amount}
                defaultValue={actionModal.row.approved_amount || actionModal.row.amount}
                required
              />
            </label>
            <label className="wide">
              Reason (required for rejection)
              <textarea name="reason" maxLength={1000} />
            </label>
            <label className="wide">
              Remarks (optional)
              <textarea name="remarks" maxLength={1000} />
            </label>
            <div className="wide">
              <button className="primary" disabled={busy}>
                Save changes
              </button>
            </div>
          </form>
        </Modal>
      )}
      {actionModal?.kind === 'set-limit' && (
        <Modal title={`Approval limit for ${actionModal.person.full_name}`} close={() => setActionModal(null)}>
          <form className="form-grid" onSubmit={submitActionModal}>
            <label className="wide">
              Approval limit (₹)
              <input name="approval_limit" type="number" step="0.01" min="0" max="100000000" defaultValue={actionModal.person.approval_limit ?? 0} required />
            </label>
            <div className="wide">
              <button className="primary" disabled={busy}>
                Save limit
              </button>
            </div>
          </form>
        </Modal>
      )}
      {actionModal?.kind === 'documents' && (
        <Modal title="Supporting documents" close={() => setActionModal(null)}>
          <div className="activation">
            {actionModal.docs.map((doc) => (
              <a key={doc.id} href={doc.signed_url || '#'} target="_blank" rel="noreferrer">
                {doc.file_name}
              </a>
            ))}
          </div>
        </Modal>
      )}
    </main>
  );
}

function money(value) {
  return `\u20B9 ${Number(value || 0).toLocaleString('en-IN', { maximumFractionDigits: 2 })}`;
}

function ExpenseTable({
  rows,
  supervisorLimit = 0,
  action,
  actionStatuses,
  secondary,
  hold,
  invoice,
  documents,
  upload,
  editDecision,
  editDecisionStatuses,
  currentUserRole,
  currentUserId,
}) {
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Expense</th>
            <th>Employee</th>
            <th>Date</th>
            <th>Requested</th>
            <th>Status</th>
            <th>Actions</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const isPending = row.status === 'pending_supervisor' || row.status === 'pending_manager';
            const canUpload = upload && (row.status === 'on_hold' && (currentUserRole === 'supervisor' || currentUserRole === 'employee'));
            const canEditDecision = editDecision && editDecisionStatuses?.includes(row.status);
            return (
              <tr key={row.id}>
                <td>
                  <b>{row.category}</b>
                  <small className="subline">{row.description}</small>
                  {row.status === 'rejected' && row.rejection_reason && <small className="subline hold-reason">Reason: {row.rejection_reason}</small>}
                  {row.status === 'on_hold' && row.information_request && <small className="subline hold-reason">Requested info: {row.information_request}</small>}
                </td>
                <td>{row.employee_name || 'You'}</td>
                <td>{String(row.expense_date).slice(0, 10)}</td>
                <td>{money(row.amount)}</td>
                <td>
                  <span className={`status status-${row.status}`}>{row.status.replaceAll('_', ' ')}</span>
                </td>
                <td className="actions">
                  {action && (!actionStatuses || actionStatuses.includes(row.status)) && (
                    <button onClick={() => action(row)}>
                      {row.status === 'pending_supervisor'
                        ? 'Approve'
                        : row.status === 'pending_manager'
                          ? 'Approve'
                          : row.status === 'approved' || row.status === 'refunded'
                            ? 'Record refund'
                            : 'Provide info'}
                    </button>
                  )}
                  {secondary && isPending && <button onClick={() => secondary(row)}>Reject</button>}
                  {hold && isPending && <button onClick={() => hold(row)}>Request info</button>}
                  {documents && <button onClick={() => void documents(row)}>View bill</button>}
                  {canUpload && <button onClick={() => upload(row)}>Attach bill</button>}
                  {invoice && (row.status === 'approved' || row.status === 'refunded') && <button onClick={() => void invoice(row)}>Invoice</button>}
                  {canEditDecision && <button onClick={() => editDecision(row)}>Edit decision</button>}
                </td>
              </tr>
            );
          })}
          {!rows.length && (
            <tr>
              <td colSpan={6} className="empty-cell">
                No expense requests found.
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

function Modal({ title, close, children }) {
  return (
    <div
      className="modal-backdrop"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) close();
      }}
    >
      <section className="modal">
        <header>
          <h2>{title}</h2>
          <button aria-label="Close" onClick={close}>
            ×
          </button>
        </header>
        {children}
      </section>
    </div>
  );
}

