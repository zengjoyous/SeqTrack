import { api } from '../api/client';
import { EmptyState, ErrorState, LoadingState, OriginBadge, PageHeader, Section, StatusBadge } from '../components/UI';
import useRequest from '../hooks/useRequest';
import { useI18n } from '../i18n';
import { formatDate, formatNumber, shortHash } from '../utils/format';

const ORIGINS = ['public_ena', 'local_upload', 'local_pipeline', 'teaching_simulation'];

export default function ImportsPage() {
  const { t, lang } = useI18n();
  const { data, loading, error, reload } = useRequest(() => api.get('/import-batches', { page_size: 100 }), []);
  const batches = data?.data || [];

  return (
    <>
      <PageHeader title={t('imports.title')} subtitle={t('imports.hint')} />
      <dl className="role-legend">
        {ORIGINS.map((origin) => <div key={origin}><dt><OriginBadge origin={origin} /></dt><dd>{t(`origin.${origin}.hint`)}</dd></div>)}
      </dl>
      <Section>
        {loading ? <LoadingState /> : error ? <ErrorState error={error} onRetry={reload} /> : !batches.length ? <EmptyState title={t('imports.empty')} /> : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr><th>{t('imports.batch')}</th><th>{t('imports.accessed')}</th><th className="num">{t('imports.counts')}</th><th>{t('imports.checksum')}</th><th>{t('runs.status')}</th></tr>
              </thead>
              <tbody>
                {batches.map((batch) => (
                  <tr key={batch.import_batch_id}>
                    <td>#{batch.import_batch_id}<div className="cell-sub">{batch.source_name}</div></td>
                    <td className="nowrap">{formatDate(batch.accessed_at, lang)}</td>
                    <td className="num nowrap">
                      {[batch.inserted_count, batch.duplicate_count, batch.updated_count, batch.rejected_count].map((value) => formatNumber(value, lang)).join(' / ')}
                    </td>
                    <td className="acc small">{shortHash(batch.subset_sha256, 16)}</td>
                    <td><StatusBadge status={batch.status} /></td>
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
