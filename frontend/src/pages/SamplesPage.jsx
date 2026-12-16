import { useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { api } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { canManageMembers } from '../auth/permissions';
import { SearchBox, Segmented } from '../components/Filters';
import SamplePicker from '../components/SamplePicker';
import { EmptyState, ErrorState, InlineError, LoadingState, Notice, PageHeader, Pagination, Section, StatusBadge } from '../components/UI';
import useProject from '../hooks/useProject';
import useRequest from '../hooks/useRequest';
import { useI18n } from '../i18n';
import { formatNumber } from '../utils/format';
import { positivePage, queryObject, updateSearchParams } from '../utils/query';

const FILTERS = ['qc_status', 'search'];

/** Owners (and admins) bring samples from projects they own into this one. */
function AddSamples({ projectId, accession, onDone }) {
  const { t } = useI18n();
  const [selected, setSelected] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  async function submit() {
    setBusy(true);
    setError(null);
    try {
      const response = await api.post(`/projects/${projectId}/samples`, { sample_ids: selected });
      setSelected([]);
      onDone(t('samples.addDone', { n: response.data.added }));
    } catch (addError) {
      setError(addError);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Section title={t('samples.addTitle')} hint={t('projectNew.samplesHint')}>
      <SamplePicker selected={selected} onChange={setSelected} currentAccession={accession} />
      <InlineError error={error} />
      <div className="form-foot">
        <button type="button" className="btn btn-primary" disabled={busy || !selected.length} onClick={submit}>
          {busy ? t('common.saving') : t('samples.addSubmit', { n: selected.length })}
        </button>
      </div>
    </Section>
  );
}

/** Sample list: accession and title, organism, current QC, file count, latest analysis. */
export default function SamplesPage() {
  const { projectId } = useParams();
  const { project, role, reloadProjects } = useProject(projectId);
  const { user } = useAuth();
  const { t, lang } = useI18n();
  const [adding, setAdding] = useState(false);
  const [notice, setNotice] = useState('');
  const [searchParams, setSearchParams] = useSearchParams();
  const page = positivePage(searchParams.get('page'));
  const params = { ...queryObject(searchParams, FILTERS), page, page_size: 20 };
  const { data, loading, error, reload } = useRequest(() => api.get(`/projects/${projectId}/samples`, params), [projectId, searchParams.toString()]);
  const samples = data?.data || [];
  const meta = data?.meta || {};
  const set = (key, value) => setSearchParams(updateSearchParams(searchParams, { [key]: value }, { resetPage: true }));

  return (
    <>
      <PageHeader
        context={<span className="acc">{project?.accession}</span>}
        title={t('samples.title')}
        actions={canManageMembers(role, user) && (
          <button type="button" className={`btn ${adding ? 'btn-quiet' : 'btn-primary'}`} onClick={() => setAdding(!adding)}>
            {adding ? t('samples.addClose') : t('samples.add')}
          </button>
        )}
      />
      <Notice>{notice}</Notice>
      {adding && project && (
        <AddSamples
          projectId={projectId}
          accession={project.accession}
          onDone={(message) => { setNotice(message); setAdding(false); reload(); reloadProjects(); }}
        />
      )}
      <div className="filterbar">
        <Segmented label={t('samples.qcFilter')} options={['passed', 'failed', 'not_assessed']} value={searchParams.get('qc_status') || ''} onChange={(value) => set('qc_status', value)} />
        <SearchBox value={searchParams.get('search')} onSearch={(value) => set('search', value)} placeholder={t('samples.searchPlaceholder')} />
      </div>
      <Section title={loading ? t('common.loading') : t('samples.count', { n: formatNumber(meta.total, lang) })}>
        {loading ? <LoadingState /> : error ? <ErrorState error={error} onRetry={reload} /> : !samples.length ? <EmptyState title={t('samples.empty')} /> : (
          <>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>{t('samples.accession')}</th>
                    <th>{t('samples.organism')}</th>
                    <th>{t('samples.qc')}</th>
                    <th className="num">{t('samples.files')}</th>
                    <th>{t('samples.latest')}</th>
                  </tr>
                </thead>
                <tbody>
                  {samples.map((sample) => (
                    <tr key={sample.sample_id}>
                      <td>
                        <Link className="link acc strong" to={`/samples/${sample.sample_id}`}>{sample.external_accession}</Link>
                        <div className="cell-sub">{sample.sample_title || sample.sample_alias}</div>
                      </td>
                      <td><em className="sci">{sample.scientific_name}</em></td>
                      <td><StatusBadge status={sample.qc_status} /></td>
                      <td className="num">{formatNumber(sample.file_count, lang)}</td>
                      <td>{sample.latest_analysis_status ? <StatusBadge status={sample.latest_analysis_status} /> : <span className="muted">{t('samples.none')}</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination meta={meta} onPageChange={(next) => setSearchParams(updateSearchParams(searchParams, { page: next }))} />
          </>
        )}
      </Section>
    </>
  );
}
