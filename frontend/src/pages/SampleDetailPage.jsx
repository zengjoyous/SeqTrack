import { useEffect, useState } from 'react';
import { Link, useOutletContext, useParams, useSearchParams } from 'react-router-dom';
import { api } from '../api/client';
import { canWrite } from '../auth/permissions';
import FileTable, { FileFilters } from '../components/FileTable';
import RunTable from '../components/RunTable';
import UploadPanel from '../components/UploadPanel';
import { EmptyState, ErrorState, InlineError, KeyValue, LoadingState, Notice, OriginBadge, PageHeader, Pagination, RoleBadge, StatusBadge, Tabs } from '../components/UI';
import useRequest from '../hooks/useRequest';
import { useI18n } from '../i18n';
import { formatDate, formatDay, formatNumber, metricLabel } from '../utils/format';
import { positivePage, queryObject, updateSearchParams } from '../utils/query';

const EMPTY_QC = { metric_name: '', metric_value: '', unit: '', qc_status: 'passed' };

function QcForm({ writable, sampleId, onSaved }) {
  const { t } = useI18n();
  const [projectId, setProjectId] = useState(String(writable[0]?.project_id || ''));
  const [form, setForm] = useState(EMPTY_QC);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [message, setMessage] = useState('');

  async function submit(event) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    setMessage('');
    try {
      const value = Number(form.metric_value);
      if (!Number.isFinite(value)) throw new Error(t('qc.valueNumber'));
      await api.post(`/samples/${sampleId}/qc`, {
        project_id: Number(projectId), metric_name: form.metric_name.trim(), metric_value: value, unit: form.unit.trim(), qc_status: form.qc_status,
      });
      setForm(EMPTY_QC);
      setMessage(t('qc.saved'));
      onSaved();
    } catch (saveError) {
      setError(saveError);
    } finally {
      setSaving(false);
    }
  }

  return (
    <form className="side-form" onSubmit={submit}>
      <h3>{t('qc.formTitle')}</h3>
      <p className="muted small">{t('qc.formHint')}</p>
      {writable.length > 1 && (
        <label className="field">
          <span>{t('qc.asProject')}</span>
          <select value={projectId} onChange={(event) => setProjectId(event.target.value)}>
            {writable.map((project) => <option key={project.project_id} value={project.project_id}>{project.accession}</option>)}
          </select>
        </label>
      )}
      <div className="form-grid-3">
        <label className="field"><span>{t('qc.metric')}</span><input required maxLength={100} value={form.metric_name} onChange={(event) => setForm({ ...form, metric_name: event.target.value })} placeholder="q30_rate" /></label>
        <label className="field"><span>{t('qc.value')}</span><input required type="number" step="any" value={form.metric_value} onChange={(event) => setForm({ ...form, metric_value: event.target.value })} /></label>
        <label className="field"><span>{t('qc.unit')}</span><input required maxLength={30} value={form.unit} onChange={(event) => setForm({ ...form, unit: event.target.value })} placeholder="%" /></label>
      </div>
      <div className="form-foot">
        <div className="segmented" role="group" aria-label={t('qc.judgement')}>
          {[['passed', t('status.passed')], ['failed', t('qc.failed')]].map(([value, label]) => (
            <button key={value} type="button" className={form.qc_status === value ? 'on' : ''} aria-pressed={form.qc_status === value} onClick={() => setForm({ ...form, qc_status: value })}>{label}</button>
          ))}
        </div>
        <button className="btn btn-primary" disabled={saving || !projectId} type="submit">{saving ? t('common.saving') : t('common.save')}</button>
      </div>
      <InlineError error={error} />
      <Notice>{message}</Notice>
    </form>
  );
}

export default function SampleDetailPage() {
  const { sampleId } = useParams();
  const { selectProject } = useOutletContext();
  const { t, lang } = useI18n();
  const [searchParams, setSearchParams] = useSearchParams();
  const tab = searchParams.get('tab') || 'info';
  const setTab = (next) => setSearchParams(updateSearchParams(new URLSearchParams(), { tab: next === 'info' ? '' : next }));
  const sampleRequest = useRequest(
    () => Promise.all([api.get(`/samples/${sampleId}`), api.get(`/samples/${sampleId}/qc`)])
      .then(([detail, qc]) => ({ detail: detail.data, qc: qc.data || [] })),
    [sampleId],
  );
  const detail = sampleRequest.data?.detail;
  const sample = detail?.sample;
  const projects = detail?.projects || [];
  const project = projects[0];
  const writable = projects.filter((item) => canWrite(item.role));

  const page = positivePage(searchParams.get('page'));
  const fileParams = { ...queryObject(searchParams, ['file_format', 'record_origin']), page, page_size: 20 };
  const files = useRequest(() => (tab === 'files' ? api.get(`/samples/${sampleId}/files`, fileParams) : Promise.resolve(null)), [sampleId, tab, searchParams.toString()]);
  const runs = useRequest(
    () => (tab === 'runs' && project && sample ? api.get('/analysis-runs', { project_id: project.project_id, search: sample.external_accession, page_size: 50 }) : Promise.resolve(null)),
    [tab, project?.project_id, sample?.external_accession],
  );

  useEffect(() => { if (project) selectProject(String(project.project_id)); }, [project, selectProject]);

  if (sampleRequest.loading && !detail) return <LoadingState />;
  if (sampleRequest.error) return <ErrorState error={sampleRequest.error} onRetry={sampleRequest.reload} />;
  if (!sample) return <EmptyState title={t('common.notFound')} />;

  const qc = sampleRequest.data.qc;
  const libraries = detail.libraries || [];

  return (
    <>
      <PageHeader
        context={project && <Link className="link" to={`/projects/${project.project_id}/samples`}>{project.accession} · {t('samples.title')}</Link>}
        title={<span className="acc">{sample.external_accession}</span>}
        subtitle={<>{sample.sample_title} · <em className="sci">{sample.scientific_name}</em></>}
        actions={<><StatusBadge status={sample.qc_status} /><OriginBadge origin={sample.record_origin} /></>}
      />

      <Tabs
        value={tab}
        onChange={setTab}
        tabs={[
          { key: 'info', label: t('sample.tab.info') },
          { key: 'sequencing', label: t('sample.tab.sequencing'), count: sample.sequencing_run_count },
          { key: 'files', label: t('sample.tab.files'), count: sample.file_count },
          { key: 'qc', label: t('sample.tab.qc'), count: qc.length },
          { key: 'runs', label: t('sample.tab.runs') },
        ]}
      />

      {tab === 'info' && (
        <dl className="kv-grid">
          <KeyValue label={t('sample.namespace')}>{sample.external_namespace}</KeyValue>
          <KeyValue label={t('sample.alias')}>{sample.sample_alias}</KeyValue>
          <KeyValue label={t('samples.organism')}><em className="sci">{sample.scientific_name}</em></KeyValue>
          <KeyValue label={t('sample.taxId')}>{sample.tax_id}</KeyValue>
          <KeyValue label={t('sample.collectionDate')}>{formatDay(sample.collection_date)}</KeyValue>
          <KeyValue label={t('sample.country')}>{sample.country}</KeyValue>
          <KeyValue label={t('sample.libraries')}>{formatNumber(sample.library_count, lang)}</KeyValue>
          <KeyValue label={t('sample.sequencingRuns')}>{formatNumber(sample.sequencing_run_count, lang)}</KeyValue>
          <KeyValue label={t('sample.projects')}>
            {projects.map((item) => (
              <span key={item.project_id} className="inline-pair"><Link className="link acc" to={`/projects/${item.project_id}`}>{item.accession}</Link><RoleBadge role={item.role} /></span>
            ))}
          </KeyValue>
        </dl>
      )}

      {tab === 'sequencing' && (!libraries.length ? <EmptyState title={t('sample.noLibraries')} /> : (
        <div className="table-wrap">
          <table>
            <thead><tr><th>{t('sample.experiment')}</th><th>{t('sample.strategy')}</th><th>{t('sample.layout')}</th><th>{t('sample.run')}</th><th>{t('sample.instrument')}</th><th>{t('sample.firstPublic')}</th></tr></thead>
            <tbody>
              {libraries.flatMap((library) => (library.sequencing_runs?.length ? library.sequencing_runs : [null]).map((run, index) => (
                <tr key={`${library.library_id}-${run?.sequencing_run_id || 'none'}`}>
                  <td className="acc">{index === 0 ? library.experiment_accession : ''}</td>
                  <td>{index === 0 ? library.library_strategy : ''}</td>
                  <td>{index === 0 ? t(`sample.layout.${library.library_layout}`) : ''}</td>
                  <td className="acc">{run?.run_accession || '—'}</td>
                  <td>{run ? [run.instrument_platform, run.instrument_model].filter(Boolean).join(' ') : '—'}</td>
                  <td>{formatDay(run?.first_public)}</td>
                </tr>
              )))}
            </tbody>
          </table>
        </div>
      ))}

      {tab === 'files' && (
        <>
          {writable.length > 0 && (
            <details className="disclosure">
              <summary>{t('sample.upload')}</summary>
              <UploadPanel projectId={writable[0].project_id} fixedSample={sample} onUploaded={() => { files.reload(); sampleRequest.reload(); }} />
            </details>
          )}
          <FileFilters searchParams={searchParams} setSearchParams={setSearchParams} />
          {files.loading ? <LoadingState /> : files.error ? <ErrorState error={files.error} onRetry={files.reload} /> : (
            <>
              <FileTable files={files.data?.data || []} />
              <Pagination meta={files.data?.meta} onPageChange={(next) => setSearchParams(updateSearchParams(searchParams, { page: next }))} />
            </>
          )}
        </>
      )}

      {tab === 'qc' && (
        <div className={writable.length ? 'with-side' : ''}>
          {!qc.length ? <EmptyState title={t('qc.empty')} /> : (
            <div className="table-wrap">
              <table>
                <thead><tr><th>{t('qc.metric')}</th><th className="num">{t('qc.value')}</th><th>{t('qc.judgement')}</th><th>{t('qc.by')}</th></tr></thead>
                <tbody>
                  {qc.map((item) => (
                    <tr key={item.qc_measurement_id}>
                      <td>{metricLabel(item.metric_name, lang)}</td>
                      <td className="num"><strong>{formatNumber(item.metric_value, lang)}</strong> <span className="muted">{item.unit}</span></td>
                      <td><StatusBadge status={item.qc_status} /></td>
                      <td>{item.measured_by_name || '—'}<div className="cell-sub">{formatDate(item.measured_at, lang)}</div></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {writable.length > 0 && <QcForm writable={writable} sampleId={sampleId} onSaved={sampleRequest.reload} />}
        </div>
      )}

      {tab === 'runs' && (runs.loading ? <LoadingState /> : !runs.data?.data?.length ? <EmptyState title={t('runs.empty')} /> : <RunTable runs={runs.data.data} />)}
    </>
  );
}
