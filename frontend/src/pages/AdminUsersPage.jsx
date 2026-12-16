import { useState } from 'react';
import { api } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { isAdmin } from '../auth/permissions';
import { EmptyState, ErrorState, InlineError, LoadingState, Notice, PageHeader, RoleBadge, Section, StatusBadge } from '../components/UI';
import useRequest from '../hooks/useRequest';
import { useI18n } from '../i18n';
import { formatNumber, roleLabel } from '../utils/format';

const EMPTY = { username: '', display_name: '', lab_title: '', research_focus: '', password: '', system_role: 'member' };

function CreateUser({ onCreated }) {
  const { t } = useI18n();
  const [form, setForm] = useState(EMPTY);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const field = (key) => ({ value: form[key], onChange: (event) => setForm({ ...form, [key]: event.target.value }) });

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const response = await api.post('/admin/users', form);
      setForm(EMPTY);
      onCreated(response.data);
    } catch (createError) {
      setError(createError);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit}>
      <div className="form-grid-3">
        <label className="field"><span>{t('users.username')}</span><input required pattern="[a-z][a-z0-9_]{2,31}" title={t('users.usernameHint')} {...field('username')} /></label>
        <label className="field"><span>{t('users.displayName')}</span><input required maxLength={100} {...field('display_name')} /></label>
        <label className="field"><span>{t('users.password')}</span><input required type="password" minLength={8} maxLength={128} autoComplete="new-password" placeholder={t('users.passwordHint')} {...field('password')} /></label>
        <label className="field"><span>{t('users.labTitle')}</span><input maxLength={100} {...field('lab_title')} /></label>
        <label className="field"><span>{t('users.focus')}</span><input maxLength={300} {...field('research_focus')} /></label>
        <label className="field">
          <span>{t('users.systemRole')}</span>
          <select {...field('system_role')}>
            <option value="member">{t('role.member')}</option>
            <option value="pi">{t('role.pi')}</option>
            <option value="admin">{t('role.admin')}</option>
          </select>
        </label>
      </div>
      <p className="muted small">{t('users.usernameHint')}</p>
      <InlineError error={error} />
      <div className="form-foot"><button className="btn btn-primary" type="submit" disabled={busy}>{busy ? t('common.saving') : t('users.create')}</button></div>
    </form>
  );
}

function EditUser({ user, projects, me, onDone, onCancel }) {
  const { t, lang } = useI18n();
  const [form, setForm] = useState({ display_name: user.display_name, lab_title: user.lab_title || '', research_focus: user.research_focus || '', system_role: user.system_role });
  const [password, setPassword] = useState('');
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const roles = Object.fromEntries(user.memberships.map((item) => [item.project_id, item.role]));

  async function act(work, message) {
    setBusy(true);
    setError(null);
    try {
      await work();
      onDone(message);
    } catch (actError) {
      setError(actError);
    } finally {
      setBusy(false);
    }
  }

  const save = (event) => { event.preventDefault(); act(() => api.patch(`/admin/users/${user.user_id}`, form), t('users.saved')); };
  const setActive = (active) => act(() => api.patch(`/admin/users/${user.user_id}`, { is_active: active }), t('users.saved'));
  const reset = () => act(() => api.post(`/admin/users/${user.user_id}/password`, { password }), t('users.passwordReset'));
  const setRole = (projectId, role) => act(
    () => (role ? api.put(`/projects/${projectId}/members/${user.user_id}`, { role }) : api.del(`/projects/${projectId}/members/${user.user_id}`)),
    t('users.saved'),
  );

  return (
    <div className="editor">
      <div className="editor-head">
        <h3>{t('users.editing', { name: user.display_name })} <span className="acc muted">{user.username}</span></h3>
        <button type="button" className="btn btn-quiet btn-sm" onClick={onCancel}>{t('common.close')}</button>
      </div>
      <InlineError error={error} />
      <form onSubmit={save}>
        <div className="form-grid-2">
          <label className="field"><span>{t('users.displayName')}</span><input required maxLength={100} value={form.display_name} onChange={(event) => setForm({ ...form, display_name: event.target.value })} /></label>
          <label className="field"><span>{t('users.labTitle')}</span><input maxLength={100} value={form.lab_title} onChange={(event) => setForm({ ...form, lab_title: event.target.value })} /></label>
          <label className="field"><span>{t('users.focus')}</span><input maxLength={300} value={form.research_focus} onChange={(event) => setForm({ ...form, research_focus: event.target.value })} /></label>
          <label className="field">
            <span>{t('users.systemRole')}</span>
            <select value={form.system_role} disabled={user.user_id === me.user_id} onChange={(event) => setForm({ ...form, system_role: event.target.value })}>
              <option value="member">{t('role.member')}</option>
              <option value="pi">{t('role.pi')}</option>
              <option value="admin">{t('role.admin')}</option>
            </select>
          </label>
        </div>
        <div className="form-foot"><button className="btn btn-primary" type="submit" disabled={busy}>{t('common.save')}</button></div>
      </form>

      <h4 className="sub">{t('users.projects')}</h4>
      <div className="role-grid">
        {projects.map((project) => (
          <label key={project.project_id} className="field field-inline">
            <span className="acc">{project.accession}</span>
            <select value={roles[project.project_id] || ''} disabled={busy || !user.is_active} onChange={(event) => setRole(project.project_id, event.target.value)}>
              <option value="">{t('users.noProjectRole')}</option>
              {['owner', 'maintainer', 'viewer'].map((role) => <option key={role} value={role}>{roleLabel(role, lang)}</option>)}
            </select>
          </label>
        ))}
      </div>

      <h4 className="sub">{t('users.resetPassword')}</h4>
      <div className="inline-form">
        <input type="password" minLength={8} maxLength={128} autoComplete="new-password" placeholder={t('users.newPassword')} aria-label={t('users.newPassword')} value={password} onChange={(event) => setPassword(event.target.value)} />
        <button type="button" className="btn btn-quiet" disabled={busy || password.length < 8} onClick={reset}>{t('users.resetPassword')}</button>
        {user.user_id !== me.user_id && (
          user.is_active
            ? <button type="button" className="btn btn-danger-quiet" disabled={busy} onClick={() => setActive(false)}>{t('users.deactivate')}</button>
            : <button type="button" className="btn btn-quiet" disabled={busy} onClick={() => setActive(true)}>{t('users.activate')}</button>
        )}
      </div>
    </div>
  );
}

export default function AdminUsersPage() {
  const { user: me } = useAuth();
  const { t, lang } = useI18n();
  const users = useRequest(() => (isAdmin(me) ? api.get('/admin/users') : Promise.resolve(null)), [me?.user_id]);
  const projects = useRequest(() => (isAdmin(me) ? api.get('/admin/projects') : Promise.resolve(null)), [me?.user_id]);
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState(null);
  const [notice, setNotice] = useState('');

  if (!isAdmin(me)) return <EmptyState title={t('error.ADMIN_REQUIRED')} />;
  const rows = users.data?.data || [];
  const editingUser = rows.find((row) => row.user_id === editing);

  return (
    <>
      <PageHeader
        title={t('users.title')}
        subtitle={t('users.hint')}
        actions={<button type="button" className={`btn ${creating ? 'btn-quiet' : 'btn-primary'}`} onClick={() => setCreating((open) => !open)}>{creating ? t('common.cancel') : t('users.create')}</button>}
      />
      <Notice>{notice}</Notice>
      {creating && (
        <Section title={t('users.create')} className="card">
          <CreateUser onCreated={(created) => { setCreating(false); setEditing(created.user_id); setNotice(t('users.created', { name: created.display_name })); users.reload(); }} />
        </Section>
      )}
      {editingUser && (
        <Section className="card">
          <EditUser
            key={editingUser.user_id}
            user={editingUser}
            projects={projects.data?.data || []}
            me={me}
            onDone={(message) => { setNotice(message); users.reload(); }}
            onCancel={() => setEditing(null)}
          />
        </Section>
      )}
      <Section title={users.loading ? t('common.loading') : t('users.count', { n: formatNumber(rows.length, lang) })}>
        {users.loading ? <LoadingState /> : users.error ? <ErrorState error={users.error} onRetry={users.reload} /> : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr><th>{t('users.displayName')}</th><th>{t('users.systemRole')}</th><th>{t('users.projects')}</th><th>{t('users.status')}</th><th><span className="sr-only">{t('common.edit')}</span></th></tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.user_id} className={row.user_id === editing ? 'is-me' : ''}>
                    <td>
                      <strong>{row.display_name}</strong>
                      <div className="cell-sub">{row.lab_title} · <span className="acc">{row.username}</span></div>
                    </td>
                    <td>{row.system_role === 'admin' ? <span className="role role-admin">{t('role.admin')}</span> : row.system_role === 'pi' ? <span className="role role-pi">{t('role.pi')}</span> : <span className="muted">{t('role.member')}</span>}</td>
                    <td>
                      {!row.memberships.length ? <span className="muted">—</span> : row.memberships.map((item) => (
                        <span key={item.project_id} className="inline-pair"><span className="acc small">{item.accession}</span><RoleBadge role={item.role} /></span>
                      ))}
                    </td>
                    <td><StatusBadge status={row.is_active ? 'active' : 'inactive'} /></td>
                    <td className="actions"><button type="button" className="btn btn-quiet btn-sm" onClick={() => setEditing(row.user_id)}>{t('common.edit')}</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>
    </>
  );
}
