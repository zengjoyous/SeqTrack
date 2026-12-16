import { Link, useParams } from 'react-router-dom';
import { api } from '../api/client';
import { writableProjects } from '../auth/permissions';
import RunRegistrationForm from '../components/RunRegistrationForm';
import { EmptyState, ErrorState, LoadingState, PageHeader } from '../components/UI';
import useProject from '../hooks/useProject';
import useRequest from '../hooks/useRequest';
import { useI18n } from '../i18n';

export default function RunNewPage() {
  const { projectId } = useParams();
  const { projects, project } = useProject(projectId);
  const { t } = useI18n();
  const workflows = useRequest(() => api.get('/workflows'), []);
  const allowed = writableProjects(projects);

  return (
    <>
      <PageHeader
        context={<Link className="link" to={`/projects/${projectId}/runs`}>{project?.accession} · {t('runs.title')}</Link>}
        title={t('register.title')}
      />
      {!allowed.length ? <EmptyState title={t('register.notAllowed')} /> : workflows.loading ? <LoadingState /> : workflows.error ? <ErrorState error={workflows.error} onRetry={workflows.reload} /> : (
        <RunRegistrationForm projects={allowed} workflows={workflows.data?.data || []} initialProjectId={projectId} />
      )}
    </>
  );
}
