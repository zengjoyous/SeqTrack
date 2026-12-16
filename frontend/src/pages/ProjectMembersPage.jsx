import { useState } from 'react';
import { useParams } from 'react-router-dom';
import { api } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { canManageMembers } from '../auth/permissions';
import { EmptyState, ErrorState, InlineError, LoadingState, Notice, PageHeader, RoleBadge, Section } from '../components/UI';
import useProject from '../hooks/useProject';
import useRequest from '../hooks/useRequest';
import { useI18n } from '../i18n';
import { formatDate, roleLabel } from '../utils/format';

const ROLES = ['owner', 'maintainer', 'viewer'];

function RoleSelect({ value, onChange, disabled, label }) {
  const { lang } = useI18n();
  return (
    <select aria-label={label} value={value} disabled={disabled} onChange={(event) => onChange(event.target.value)}>
      {ROLES.map((role) => <option key={role} value={role}>{roleLabel(role, lang)}</option>)}
    </select>
  );
}

function AddMember({ projectId, members, onAdded }) {
  const { t } = useI18n();
  const directory = useRequest(() => api.get('/users'), []);
  const [userId, setUserId] = useState('');
  const [role, setRole] = useState('viewer');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const present = new Set(members.map((member) => member.user_id));
  const candidates = (directory.data?.data || []).filter((user) => !present.has(user.user_id));

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const response = await api.put(`/projects/${projectId}/members/${userId}`, { role });
      setUserId('');
      onAdded(t('members.added', { name: response.data.display_name }));
    } catch (addError) {
      setError(addError);
    } finally {
      setBusy(false);
    }
  }

  if (directory.loading) return <LoadingState compact />;
  if (directory.error) return <InlineError error={directory.error} />;
  if (!candidates.length) return <p className="muted small">{t('members.everyoneIn')}</p>;
  return (
    <form className="inline-form" onSubmit={submit}>
      <select required aria-label={t('members.person')} value={userId} onChange={(event) => setUserId(event.target.value)}>
        <option value="">{t('members.chooseUser')}</option>
        {candidates.map((user) => <option key={user.user_id} value={user.user_id}>{user.display_name} · {user.username}{user.lab_title ? ` · ${user.lab_title}` : ''}</option>)}
      </select>
      <RoleSelect label={t('members.role')} value={role} onChange={setRole} />
      <button className="btn btn-primary" type="submit" disabled={busy || !userId}>{t('members.add')}</button>
      <InlineError error={error} />
    </form>
  );
}

/** Everyone in the project sees who is in it; owners and admins can change it. */
export default function ProjectMembersPage() {
  const { projectId } = useParams();
  const { project, role, reloadProjects } = useProject(projectId);
  const { user, refresh } = useAuth();
  const { t, lang } = useI18n();
  const { data, loading, error, reload } = useRequest(() => api.get(`/projects/${projectId}/members`), [projectId]);
  const [notice, setNotice] = useState('');
  const [actionError, setActionError] = useState(null);
  const manage = canManageMembers(role, user);
  const members = data?.data || [];

  async function after(message) {
    setNotice(message);
    setActionError(null);
    reload();
    reloadProjects();
    await refresh();
  }

  async function changeRole(member, next) {
    try {
      await api.put(`/projects/${projectId}/members/${member.user_id}`, { role: next });
      await after(t('members.changed', { name: member.display_name, role: roleLabel(next, lang) }));
    } catch (changeError) {
      setActionError(changeError);
    }
  }

  async function remove(member) {
    if (!window.confirm(t('members.confirmRemove', { name: member.display_name }))) return;
    try {
      await api.del(`/projects/${projectId}/members/${member.user_id}`);
      await after(t('members.removed', { name: member.display_name }));
    } catch (removeError) {
      setActionError(removeError);
    }
  }

  return (
    <>
      <PageHeader
        context={<span className="acc">{project?.accession}</span>}
        title={t('members.title')}
        subtitle={manage ? t('members.hint.manage') : t('members.hint.read')}
      />
      <Notice>{notice}</Notice>
      <InlineError error={actionError} />
      {manage && (
        <Section title={t('members.add')} className="card">
          <AddMember projectId={projectId} members={members} onAdded={after} />
        </Section>
      )}
      <Section>
        {loading ? <LoadingState /> : error ? <ErrorState error={error} onRetry={reload} /> : !members.length ? <EmptyState /> : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{t('members.person')}</th>
                  <th>{t('members.role')}</th>
                  <th>{t('members.grantedBy')}</th>
                  <th>{t('members.since')}</th>
                  {manage && <th><span className="sr-only">{t('common.remove')}</span></th>}
                </tr>
              </thead>
              <tbody>
                {members.map((member) => (
                  <tr key={member.user_id} className={member.user_id === user?.user_id ? 'is-me' : ''}>
                    <td>
                      <strong>{member.display_name}</strong>
                      {member.user_id === user?.user_id && <span className="tag">{t('common.you')}</span>}
                      <div className="cell-sub">{member.lab_title} · <span className="acc">{member.username}</span></div>
                    </td>
                    <td>
                      {manage
                        ? <RoleSelect label={`${member.display_name} ${t('members.role')}`} value={member.role} onChange={(next) => changeRole(member, next)} />
                        : <RoleBadge role={member.role} />}
                    </td>
                    <td>{member.granted_by_name || '—'}</td>
                    <td className="nowrap">{formatDate(member.updated_at, lang, false)}</td>
                    {manage && <td className="actions"><button type="button" className="btn btn-text btn-sm" onClick={() => remove(member)}>{t('common.remove')}</button></td>}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>
      <Section title={t('members.role')}>
        <dl className="role-legend">
          {ROLES.map((item) => <div key={item}><dt><RoleBadge role={item} /></dt><dd>{t(`role.${item}.can`)}</dd></div>)}
        </dl>
      </Section>
    </>
  );
}
