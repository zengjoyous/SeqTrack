import { Link } from 'react-router-dom';
import { useI18n } from '../i18n';
import { formatDate } from '../utils/format';
import { StatusBadge } from './UI';

/** One row per analysis attempt: what, on which sample, with which workflow, and where it stands. */
export default function RunTable({ runs, compact = false, showProject = false, action }) {
  const { t, lang } = useI18n();
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>{t('runs.name')}</th>
            {showProject && <th>{t('register.project')}</th>}
            <th>{t('runs.workflow')}</th>
            <th>{t('runs.status')}</th>
            <th>{t('runs.review')}</th>
            {!compact && <th>{t('runs.creator')}</th>}
            <th>{action ? t('reviews.finished') : t('runs.created')}</th>
            {action && <th><span className="sr-only">{t('common.view')}</span></th>}
          </tr>
        </thead>
        <tbody>
          {runs.map((run) => (
            <tr key={run.analysis_run_id}>
              <td>
                <Link className="link strong" to={`/runs/${run.analysis_run_id}`}>{run.run_label}</Link>
                <div className="cell-sub acc">{run.sample_accession}</div>
              </td>
              {showProject && <td className="acc">{run.project_accession}</td>}
              <td>
                {run.workflow_name} <span className="muted acc">{run.version}</span>
                {run.workflow_origin === 'builtin_pipeline' && <span className="tag">{t('runs.builtin')}</span>}
              </td>
              <td><StatusBadge status={run.status} /></td>
              <td>{run.status === 'succeeded' ? <StatusBadge status={run.review_status} /> : <span className="muted">—</span>}</td>
              {!compact && <td>{run.creator_name}</td>}
              <td className="nowrap">{formatDate(action ? run.finished_at : run.created_at, lang)}</td>
              {action && <td className="actions">{action(run)}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
