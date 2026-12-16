import { Link, useLocation, useParams } from 'react-router-dom';
import { api } from '../api/client';
import { canReview, canWrite } from '../auth/permissions';
import RunTable from '../components/RunTable';
import { EmptyState, LoadingState, Notice, PageHeader, RoleBadge, Section, Stat } from '../components/UI';
import useProject from '../hooks/useProject';
import useRequest from '../hooks/useRequest';
import { useI18n } from '../i18n';
import { formatNumber, percent } from '../utils/format';

function Todo({ projectId, role, stats }) {
  const { t } = useI18n();
  const count = (status) => Number(stats?.status_counts?.find((item) => item.status === status)?.count || 0);
  const base = `/projects/${projectId}/runs`;
  const items = [];
  if (canReview(role) && stats?.awaiting_review_count) {
    items.push({ to: '/reviews', tone: 'g', text: t('overview.todo.review', { n: stats.awaiting_review_count }) });
  }
  if (canWrite(role)) {
    if (count('created')) items.push({ to: `${base}?status=created`, tone: 'n', text: t('overview.todo.created', { n: count('created') }) });
    if (count('running')) items.push({ to: `${base}?status=running`, tone: 'c', text: t('overview.todo.running', { n: count('running') }) });
    if (count('failed')) items.push({ to: `${base}?status=failed`, tone: 't', text: t('overview.todo.failed', { n: count('failed') }) });
  }
  if (!canWrite(role)) return <p className="muted">{t('common.readOnly')}</p>;
  if (!items.length) return <p className="muted">{t('overview.todoNone')}</p>;
  return (
    <ul className="todo">
      {items.map((item) => (
        <li key={item.to}><Link to={item.to} className={`todo-item tone-${item.tone}`}><span className="dot" />{item.text}<span className="todo-go">›</span></Link></li>
      ))}
    </ul>
  );
}

export default function OverviewPage() {
  const { projectId } = useParams();
  const created = useLocation().state?.created;
  const { project, role, stats } = useProject(projectId);
  const { t, lang } = useI18n();
  const recent = useRequest(() => api.get('/analysis-runs', { project_id: projectId, page_size: 6 }), [projectId]);

  if (!project) return <LoadingState />;
  const judged = Number(project.qc_passed_count || 0) + Number(project.qc_failed_count || 0);
  const workflows = (stats?.workflow_summary || []).filter((item) => item.run_count > 0);

  return (
    <>
      <PageHeader
        context={<span className="acc">{project.accession}</span>}
        title={project.title}
        subtitle={project.description || undefined}
        actions={<span className="header-role"><span className="muted small">{t('overview.myRole')}</span><RoleBadge role={role} /></span>}
      />

      {created && (
        <Notice>
          <span>
            {t('projectNew.done', { accession: created })}{' '}
            <Link className="link" to={`/projects/${projectId}/members`}>{t('projectNew.doneMembers')}</Link>
            {' · '}
            <Link className="link" to={`/projects/${projectId}/samples`}>{t('projectNew.doneSamples')}</Link>
          </span>
        </Notice>
      )}

      <div className="stats">
        <Stat LinkComponent={Link} to={`/projects/${projectId}/samples`} label={t('overview.samples')} value={formatNumber(project.sample_count, lang)} />
        <Stat
          LinkComponent={Link}
          to={`/projects/${projectId}/samples?qc_status=passed`}
          label={t('overview.qcPassed')}
          value={judged ? `${percent(project.qc_passed_count, judged)}%` : '—'}
          sub={t('overview.ofJudged', { n: judged })}
        />
        <Stat LinkComponent={Link} to={`/projects/${projectId}/files`} label={t('overview.files')} value={formatNumber(project.file_count, lang)} />
        <Stat LinkComponent={Link} to={`/projects/${projectId}/runs`} label={t('overview.runs')} value={formatNumber(project.analysis_run_count, lang)} />
      </div>

      <div className="overview-grid">
        <Section title={t('overview.todo')}>
          <Todo projectId={projectId} role={role} stats={stats} />
        </Section>
        <Section title={t('overview.workflows')}>
          {!workflows.length ? <p className="muted">—</p> : (
            <table className="table-plain">
              <thead><tr><th>{t('runs.workflow')}</th><th className="num">{t('overview.runCount')}</th><th className="num">{t('overview.successRate')}</th></tr></thead>
              <tbody>
                {workflows.map((item) => (
                  <tr key={item.workflow_version_id}>
                    <td>{item.workflow_name} <span className="muted acc">{item.version}</span></td>
                    <td className="num">{item.run_count}</td>
                    <td className="num">{item.success_rate_percent == null ? '—' : `${Math.round(item.success_rate_percent)}%`}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Section>
      </div>

      <Section title={t('overview.recent')} action={<Link className="link" to={`/projects/${projectId}/runs`}>{t('overview.allRuns')} ›</Link>}>
        {recent.loading ? <LoadingState compact /> : !recent.data?.data?.length ? <EmptyState title={t('runs.empty')} /> : (
          <RunTable runs={recent.data.data} compact />
        )}
      </Section>
    </>
  );
}
