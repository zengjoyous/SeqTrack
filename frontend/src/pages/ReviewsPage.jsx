import { Link } from 'react-router-dom';
import { api } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { ownsAnyProject } from '../auth/permissions';
import RunTable from '../components/RunTable';
import { EmptyState, ErrorState, LoadingState, PageHeader, Section } from '../components/UI';
import useRequest from '../hooks/useRequest';
import { useI18n } from '../i18n';

export default function ReviewsPage() {
  const { user } = useAuth();
  const { t } = useI18n();
  const owner = ownsAnyProject(user);
  const { data, loading, error, reload } = useRequest(
    () => (owner ? api.get('/analysis-runs', { review_queue: 1, page_size: 100 }) : Promise.resolve(null)),
    [owner],
  );
  const runs = data?.data || [];

  return (
    <>
      <PageHeader title={t('reviews.title')} subtitle={t('reviews.hint')} />
      <Section>
        {!owner ? <EmptyState title={t('reviews.notOwner')} /> : loading ? <LoadingState /> : error ? <ErrorState error={error} onRetry={reload} /> : !runs.length ? <EmptyState title={t('reviews.empty')} /> : (
          <RunTable
            runs={runs}
            showProject
            action={(run) => <Link className="btn btn-quiet btn-sm" to={`/runs/${run.analysis_run_id}`}>{t('reviews.open')}</Link>}
          />
        )}
      </Section>
    </>
  );
}
