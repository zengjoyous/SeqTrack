import { useState } from 'react';
import { useParams, useSearchParams } from 'react-router-dom';
import { api } from '../api/client';
import { canWrite } from '../auth/permissions';
import FileTable, { FileFilters } from '../components/FileTable';
import UploadPanel from '../components/UploadPanel';
import { ErrorState, LoadingState, PageHeader, Pagination, Section } from '../components/UI';
import useProject from '../hooks/useProject';
import useRequest from '../hooks/useRequest';
import { useI18n } from '../i18n';
import { formatNumber } from '../utils/format';
import { positivePage, queryObject, updateSearchParams } from '../utils/query';

export default function FilesPage() {
  const { projectId } = useParams();
  const { project, role, reloadProjects } = useProject(projectId);
  const { t, lang } = useI18n();
  const [searchParams, setSearchParams] = useSearchParams();
  const [uploading, setUploading] = useState(false);
  const page = positivePage(searchParams.get('page'));
  const params = { ...queryObject(searchParams, ['file_format', 'record_origin']), page, page_size: 20 };
  const { data, loading, error, reload } = useRequest(() => api.get(`/projects/${projectId}/files`, params), [projectId, searchParams.toString()]);
  const samples = useRequest(() => (uploading ? api.get(`/projects/${projectId}/samples`, { page_size: 100 }) : Promise.resolve(null)), [projectId, uploading]);
  const writer = canWrite(role);

  return (
    <>
      <PageHeader
        context={<span className="acc">{project?.accession}</span>}
        title={t('files.title')}
        actions={writer && (
          <button type="button" className={`btn ${uploading ? 'btn-quiet' : 'btn-primary'}`} aria-expanded={uploading} onClick={() => setUploading((open) => !open)}>
            {uploading ? t('files.uploadClose') : t('files.upload')}
          </button>
        )}
      />
      {uploading && writer && (
        <Section className="card">
          <UploadPanel projectId={projectId} samples={samples.data?.data} onUploaded={() => { reload(); reloadProjects(); }} />
        </Section>
      )}
      <FileFilters searchParams={searchParams} setSearchParams={setSearchParams} />
      <Section title={loading ? t('common.loading') : t('files.count', { n: formatNumber(data?.meta?.total, lang) })}>
        {loading ? <LoadingState /> : error ? <ErrorState error={error} onRetry={reload} /> : (
          <>
            <FileTable files={data?.data || []} />
            <Pagination meta={data?.meta} onPageChange={(next) => setSearchParams(updateSearchParams(searchParams, { page: next }))} />
          </>
        )}
      </Section>
    </>
  );
}
