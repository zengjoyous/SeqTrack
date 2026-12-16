import { Link, useParams, useSearchParams } from 'react-router-dom';
import { api } from '../api/client';
import { canWrite } from '../auth/permissions';
import { SearchBox, Segmented } from '../components/Filters';
import RunTable from '../components/RunTable';
import { EmptyState, ErrorState, LoadingState, PageHeader, Pagination, Section } from '../components/UI';
import useProject from '../hooks/useProject';
import useRequest from '../hooks/useRequest';
import { useI18n } from '../i18n';
import { formatNumber } from '../utils/format';
import { positivePage, queryObject, updateSearchParams } from '../utils/query';

const FILTERS = ['status', 'review_status', 'search'];

export default function RunsPage() {
  const { projectId } = useParams();
  const { project, role } = useProject(projectId);
  const { t, lang } = useI18n();
  const [searchParams, setSearchParams] = useSearchParams();
  const page = positivePage(searchParams.get('page'));
  const params = { ...queryObject(searchParams, FILTERS), project_id: projectId, page, page_size: 20 };
  const { data, loading, error, reload } = useRequest(() => api.get('/analysis-runs', params), [projectId, searchParams.toString()]);
  const runs = data?.data || [];
  const meta = data?.meta || {};
  const set = (key, value) => setSearchParams(updateSearchParams(searchParams, { [key]: value }, { resetPage: true }));

  return (
    <>
      <PageHeader
        context={<span className="acc">{project?.accession}</span>}
        title={t('runs.title')}
        actions={canWrite(role) && <Link className="btn btn-primary" to={`/projects/${projectId}/runs/new`}>{t('runs.new')}</Link>}
      />
      <div className="filterbar">
        <Segmented label={t('runs.status')} options={['created', 'running', 'succeeded', 'failed']} value={searchParams.get('status') || ''} onChange={(value) => set('status', value)} />
        <select aria-label={t('runs.review')} value={searchParams.get('review_status') || ''} onChange={(event) => set('review_status', event.target.value)}>
          <option value="">{t('runs.anyReview')}</option>
          {['pending', 'approved', 'rejected'].map((value) => <option key={value} value={value}>{t(`status.${value}`)}</option>)}
        </select>
        <SearchBox value={searchParams.get('search')} onSearch={(value) => set('search', value)} placeholder={t('runs.searchPlaceholder')} />
      </div>
      <Section title={loading ? t('common.loading') : t('runs.count', { n: formatNumber(meta.total, lang) })}>
        {loading ? <LoadingState /> : error ? <ErrorState error={error} onRetry={reload} /> : !runs.length ? <EmptyState title={t('runs.empty')} /> : (
          <>
            <RunTable runs={runs} />
            <Pagination meta={meta} onPageChange={(next) => setSearchParams(updateSearchParams(searchParams, { page: next }))} />
          </>
        )}
      </Section>
    </>
  );
}
