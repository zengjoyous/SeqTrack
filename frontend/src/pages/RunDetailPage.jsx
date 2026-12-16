import { useEffect, useState } from 'react';
import { Link, useNavigate, useOutletContext, useParams } from 'react-router-dom';
import { api } from '../api/client';
import { canReview, canWrite } from '../auth/permissions';
import FileTable from '../components/FileTable';
import { EmptyState, ErrorState, InlineError, KeyValue, LoadingState, Notice, OriginBadge, PageHeader, Section, StatusBadge, Tabs, toneFor } from '../components/UI';
import useRequest from '../hooks/useRequest';
import { useI18n } from '../i18n';
import { formatBytes, formatDate, formatNumber, metricLabel, prettyJson, shortHash, statusLabel } from '../utils/format';

/* ---------- State track ---------- */

function StateTrack({ run, events }) {
  const { t, lang } = useI18n();
  const at = (status) => events.find((event) => event.to_status === status)?.event_at;
  const order = ['created', 'running', run.status === 'failed' ? 'failed' : 'succeeded'];
  const reached = order.indexOf(run.status);
  const reviewed = run.review_status !== 'pending';
  const steps = order.map((status, index) => ({
    key: status, label: statusLabel(status, lang), time: at(status), done: index <= reached,
    current: index === reached && !(run.status === 'succeeded' && reviewed), tone: toneFor(status),
  }));
  if (run.status !== 'failed') {
    steps.push({
      key: 'review',
      label: reviewed ? statusLabel(run.review_status, lang) : t('run.awaitingReview'),
      time: run.reviewed_at, done: reviewed, current: run.status === 'succeeded' && !reviewed,
      tone: reviewed ? toneFor(run.review_status) : 'g',
    });
  }
  return (
    <ol className="state-track" aria-label={t('run.state')}>
      {steps.map((step) => (
        <li key={step.key} className={`${step.done ? 'done' : ''} ${step.current ? 'current' : ''} tone-${step.tone}`}>
          <span className="state-node" aria-hidden="true" />
          <span className="state-label">{step.label}</span>
          <span className="state-time">{step.time ? formatDate(step.time, lang) : step.done ? '' : t('run.notYet')}</span>
        </li>
      ))}
    </ol>
  );
}

/* ---------- Provenance ---------- */

function Provenance({ run, provenance }) {
  const { t, lang } = useI18n();
  const inputs = provenance.inputs || [];
  const outputs = provenance.outputs || [];
  const files = (list) => list.slice(0, 3).map((file) => <span key={file.file_id} className="acc prov-file" title={file.file_name}>{file.file_name}</span>);
  const ancestors = [...(provenance.retry_ancestors || [])].reverse();
  const descendants = provenance.retry_descendants || [];
  const chain = [...ancestors, { ...run, current: true }, ...descendants];
  return (
    <>
      <div className="prov">
        <div className="prov-node"><span className="prov-kind">{t('run.prov.project')}</span><Link className="link acc" to={`/projects/${run.project_id}`}>{run.project_accession}</Link></div>
        <div className="prov-node"><span className="prov-kind">{t('run.prov.sample')}</span><Link className="link acc" to={`/samples/${run.sample_id}`}>{run.sample_accession}</Link></div>
        <div className="prov-node">
          <span className="prov-kind">{t('run.prov.inputs', { n: inputs.length })}</span>
          {files(inputs)}
          {inputs.length > 3 && <span className="muted small">{t('run.prov.more', { n: inputs.length - 3 })}</span>}
        </div>
        <div className="prov-node"><span className="prov-kind">{t('run.prov.workflow')}</span><span>{run.workflow_name} <span className="acc">{run.version}</span></span></div>
        <div className={`prov-node prov-run tone-${toneFor(run.status)}`}><span className="prov-kind">{t('run.prov.run')}</span><span>#{run.analysis_run_id} {statusLabel(run.status, lang)}</span></div>
        <div className={`prov-node ${outputs.length ? 'tone-a' : 'prov-pending'}`}>
          <span className="prov-kind">{t('run.prov.outputs', { n: outputs.length })}</span>
          {outputs.length ? files(outputs) : <span className="muted small">{run.status === 'failed' ? t('run.prov.failedNoOutput') : t('run.prov.noOutput')}</span>}
        </div>
      </div>
      {chain.length > 1 && (
        <>
          <h3 className="sub">{t('run.lineage')}</h3>
          <p className="muted small">{t('run.lineageHint')}</p>
          <ol className="lineage">
            {chain.map((item, index) => (
              <li key={item.analysis_run_id} className={`tone-${toneFor(item.status)} ${item.current ? 'current' : ''}`}>
                <span className="lineage-n">{t('run.attempt', { n: index + 1 })}</span>
                {item.current ? <strong>{item.run_label}</strong> : <Link className="link" to={`/runs/${item.analysis_run_id}`}>{item.run_label}</Link>}
                <StatusBadge status={item.status} />
                {item.failure_reason && <span className="lineage-reason">{item.failure_reason}</span>}
              </li>
            ))}
          </ol>
        </>
      )}
    </>
  );
}

/* ---------- Actions: only what the state and the caller's role allow ---------- */

function useAction(onDone) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  async function run(path, body, message) {
    setBusy(true);
    setError(null);
    try {
      const response = await api.post(path, body);
      onDone(response, message);
    } catch (actionError) {
      setError(actionError);
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, run };
}

function CompletionForm({ run, onDone }) {
  const { t } = useI18n();
  const staging = useRequest(() => api.get(`/projects/${run.project_id}/staging-files`), [run.project_id]);
  const [selected, setSelected] = useState({});
  const action = useAction(onDone);
  const files = staging.data?.data || [];
  const chosen = Object.entries(selected);
  // Output roles, and whether each is required, are fixed by the workflow definition.
  const declared = run.workflow_outputs || [];
  const requiredRoles = declared.filter((item) => item.required).map((item) => item.role);
  const missing = requiredRoles.filter((role) => !chosen.some(([, item]) => item.role === role));
  const guessRole = (name) => {
    const free = requiredRoles.find((role) => !Object.values(selected).some((item) => item.role === role));
    const byExtension = name.endsWith('.vcf') ? 'variants' : name.endsWith('.tsv') ? 'gene_counts' : name.endsWith('.json') ? 'qc_summary' : 'report';
    return declared.some((item) => item.role === byExtension) ? byExtension : free || declared[0]?.role || '';
  };

  function toggle(name) {
    setSelected((current) => {
      const next = { ...current };
      if (next[name]) delete next[name];
      else next[name] = { role: guessRole(name) };
      return next;
    });
  }
  const update = (name, patch) => setSelected((current) => ({ ...current, [name]: { ...current[name], ...patch } }));

  return (
    <form className="action-card" onSubmit={(event) => {
      event.preventDefault();
      action.run(`/analysis-runs/${run.analysis_run_id}/completion`, {
        outputs: chosen.map(([name, item]) => ({ file_name: name, output_role: item.role })),
      }, t('action.complete.ok'));
    }}>
      <h3>{t('action.complete.title')}</h3>
      <p className="muted small">{t('action.complete.hint')}</p>
      {staging.loading ? <LoadingState compact /> : staging.error ? <InlineError error={staging.error} /> : !files.length ? (
        <p className="hint">{t('action.complete.empty', { acc: run.project_accession })}</p>
      ) : (
        <div className="table-wrap">
          <table className="table-plain">
            <thead><tr><th /><th>{t('action.complete.stagingFile')}</th><th>{t('files.role')}</th></tr></thead>
            <tbody>
              {files.map((file) => {
                const item = selected[file.file_name];
                return (
                  <tr key={file.file_name}>
                    <td><input type="checkbox" checked={Boolean(item)} onChange={() => toggle(file.file_name)} aria-label={file.file_name} /></td>
                    <td><span className="file-name">{file.file_name}</span><div className="cell-sub">{file.file_format} · {formatBytes(file.size_bytes)} · <span className="acc">{shortHash(file.checksum_value, 10)}</span></div></td>
                    <td>
                      <select className="input-sm" disabled={!item} value={item?.role || ''} onChange={(event) => update(file.file_name, { role: event.target.value })} aria-label={`${file.file_name} ${t('files.role')}`}>
                        {!item && <option value="" />}
                        {declared.map((entry) => (
                          <option key={entry.role} value={entry.role}>{entry.role}{entry.required ? ` · ${t('files.required')}` : ''}</option>
                        ))}
                      </select>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <InlineError error={action.error} />
      {chosen.length > 0 && missing.length > 0 && <p className="hint hint-g">{t('action.complete.missingRoles', { roles: missing.join(', ') })}</p>}
      <div className="action-foot">
        <button type="button" className="btn btn-text btn-sm" onClick={staging.reload}>{t('action.complete.reload')}</button>
        <button className="btn btn-primary" type="submit" disabled={action.busy || !chosen.length || missing.length > 0}>{action.busy ? t('action.busy') : t('action.complete.button', { n: chosen.length })}</button>
      </div>
    </form>
  );
}

function FailForm({ run, onDone }) {
  const { t } = useI18n();
  const [reason, setReason] = useState('');
  const action = useAction(onDone);
  return (
    <form className="action-card" onSubmit={(event) => { event.preventDefault(); action.run(`/analysis-runs/${run.analysis_run_id}/fail`, { reason: reason.trim() }, t('action.fail.ok')); }}>
      <h3>{t('action.fail.title')}</h3>
      <p className="muted small">{t('action.fail.hint')}</p>
      <label className="field"><span>{t('action.fail.reason')}</span><textarea required rows={2} maxLength={1000} value={reason} onChange={(event) => setReason(event.target.value)} placeholder={t('action.fail.placeholder')} /></label>
      <InlineError error={action.error} />
      <div className="action-foot"><button className="btn btn-danger" type="submit" disabled={action.busy || !reason.trim()}>{action.busy ? t('action.busy') : t('action.fail.button')}</button></div>
    </form>
  );
}

function ReviewForm({ run, onDone }) {
  const { t } = useI18n();
  const [note, setNote] = useState('');
  const action = useAction(onDone);
  const decide = (decision) => action.run(
    `/analysis-runs/${run.analysis_run_id}/review`,
    { decision, ...(note.trim() ? { note: note.trim() } : {}) },
    t(decision === 'approved' ? 'action.review.approved' : 'action.review.rejected'),
  );
  return (
    <form className="action-card" onSubmit={(event) => event.preventDefault()}>
      <h3>{t('action.review.title')}</h3>
      <p className="muted small">{t('action.review.hint')}</p>
      <label className="field"><span>{t('action.review.note')}</span><textarea rows={2} maxLength={1000} value={note} onChange={(event) => setNote(event.target.value)} placeholder={t('action.review.placeholder')} /></label>
      <InlineError error={action.error} />
      <div className="action-foot">
        <button type="button" className="btn btn-danger-quiet" disabled={action.busy || !note.trim()} title={note.trim() ? '' : t('action.review.rejectNeedsNote')} onClick={() => decide('rejected')}>{t('action.review.reject')}</button>
        <button type="button" className="btn btn-primary" disabled={action.busy} onClick={() => decide('approved')}>{t('action.review.approve')}</button>
      </div>
    </form>
  );
}

function NextStep({ run, role, retryOf, onChanged }) {
  const { t } = useI18n();
  const navigate = useNavigate();
  const simple = useAction(onChanged);
  const retry = useAction((response) => navigate(`/runs/${response.data.analysis_run_id}`));
  const [retryLabel, setRetryLabel] = useState('');
  useEffect(() => setRetryLabel(''), [run.analysis_run_id]);
  const builtin = run.workflow_origin === 'builtin_pipeline';
  const writer = canWrite(role);

  if (run.status === 'succeeded') {
    if (run.review_status !== 'pending') return null;
    if (canReview(role)) return <ReviewForm run={run} onDone={onChanged} />;
    return <p className="hint">{t('run.waitOwner')}</p>;
  }
  if (!writer) return <p className="hint">{t('run.viewerHint')}</p>;

  if (run.status === 'created') {
    const [title, hint, button, path, message] = builtin
      ? ['action.execute.title', 'action.execute.hint', 'action.execute.button', 'execute', null]
      : ['action.start.title', 'action.start.hint', 'action.start.button', 'start', t('action.start.ok')];
    return (
      <div className="action-card">
        <h3>{t(title)}</h3>
        <p className="muted small">{t(hint)}</p>
        <InlineError error={simple.error} />
        <div className="action-foot">
          <button type="button" className="btn btn-primary" disabled={simple.busy} onClick={() => simple.run(`/analysis-runs/${run.analysis_run_id}/${path}`, undefined, message)}>
            {simple.busy ? (builtin ? t('action.execute.busy') : t('action.busy')) : t(button)}
          </button>
        </div>
      </div>
    );
  }
  if (run.status === 'running') {
    return builtin ? (
      <div className="action-split"><p className="hint">{t('action.stuck')}</p><FailForm run={run} onDone={onChanged} /></div>
    ) : (
      <div className="action-split"><CompletionForm run={run} onDone={onChanged} /><FailForm run={run} onDone={onChanged} /></div>
    );
  }
  // failed: a failure is retried once; later attempts continue from the retry
  if (retryOf) {
    return (
      <p className="hint">
        {t('action.retry.done')}{' '}
        <Link className="link" to={`/runs/${retryOf.analysis_run_id}`}>{retryOf.run_label}</Link>
      </p>
    );
  }
  return (
    <form className="action-card" onSubmit={(event) => { event.preventDefault(); retry.run(`/analysis-runs/${run.analysis_run_id}/retry`, retryLabel.trim() ? { run_label: retryLabel.trim() } : {}); }}>
      <h3>{t('action.retry.title')}</h3>
      <p className="muted small">{t('action.retry.hint')}</p>
      <label className="field"><span>{t('action.retry.label', { label: run.run_label })}</span><input maxLength={150} value={retryLabel} onChange={(event) => setRetryLabel(event.target.value)} /></label>
      <InlineError error={retry.error} />
      <div className="action-foot"><button className="btn btn-primary" type="submit" disabled={retry.busy}>{retry.busy ? t('action.busy') : t('action.retry.button')}</button></div>
    </form>
  );
}

/* ---------- Metrics ---------- */

function MetricList({ metrics }) {
  const { t, lang } = useI18n();
  return (
    <>
      <ul className="metric-list">
        {metrics.map((metric) => {
          const pct = metric.unit === '%' ? Math.max(0, Math.min(100, Number(metric.metric_value))) : null;
          return (
            <li key={metric.qc_measurement_id} className={`tone-${toneFor(metric.qc_status)}`}>
              <span className="metric-name">{metricLabel(metric.metric_name, lang)}</span>
              <span className="metric-value"><strong>{formatNumber(metric.metric_value, lang)}</strong> <span className="muted">{metric.unit}</span></span>
              <span className="meter" aria-hidden="true">{pct != null && <span style={{ width: `${pct}%` }} />}</span>
              <StatusBadge status={metric.qc_status} />
            </li>
          );
        })}
      </ul>
      <p className="muted small">{t('run.metricsHint')}</p>
    </>
  );
}

/* ---------- Page ---------- */

export default function RunDetailPage() {
  const { runId } = useParams();
  const { projects, selectProject, reloadProjects } = useOutletContext();
  const { t, lang } = useI18n();
  const [notice, setNotice] = useState(null);
  const [tab, setTab] = useState(null);
  const request = useRequest(
    () => Promise.all([
      api.get(`/analysis-runs/${runId}/provenance`),
      api.get(`/analysis-runs/${runId}/events`),
      api.get(`/analysis-runs/${runId}/qc`),
    ]).then(([provenance, events, qc]) => ({ provenance: provenance.data, events: events.data || [], qc: qc.data || [] })),
    [runId],
  );
  const provenance = request.data?.provenance;
  const run = provenance?.run;
  const events = request.data?.events || [];
  const metrics = request.data?.qc || [];
  const role = projects.find((item) => String(item.project_id) === String(run?.project_id))?.role || null;

  useEffect(() => { if (run?.project_id) selectProject(String(run.project_id)); }, [run?.project_id, selectProject]);
  useEffect(() => { setNotice(null); setTab(null); }, [runId]);

  if (request.loading && !provenance) return <LoadingState />;
  if (request.error) return <ErrorState error={request.error} onRetry={request.reload} />;
  if (!run) return <EmptyState title={t('common.notFound')} />;

  const activeTab = tab || (metrics.length ? 'metrics' : 'provenance');

  function changed(response, message) {
    if (message === null) {
      const ok = response?.data?.status === 'succeeded';
      setNotice({ tone: ok ? 'ok' : 'error', text: t(ok ? 'action.execute.ok' : 'action.execute.failed') });
      setTab(ok ? 'metrics' : null);
    } else {
      setNotice({ tone: 'ok', text: message });
    }
    request.reload();
    reloadProjects();
  }

  const next = <NextStep run={run} role={role} retryOf={(provenance.retry_descendants || [])[0]} onChanged={changed} />;
  const showNext = !(run.status === 'succeeded' && run.review_status !== 'pending');

  return (
    <>
      <PageHeader
        context={<Link className="link" to={`/projects/${run.project_id}/runs`}>{run.project_accession} · {t('runs.title')}</Link>}
        title={run.run_label}
        subtitle={t('run.by', { who: run.creator_title ? (lang === 'zh' ? `${run.creator_name}（${run.creator_title}）` : `${run.creator_name} (${run.creator_title})`) : run.creator_name, when: formatDate(run.created_at, lang) })}
        actions={<><StatusBadge status={run.status} /><OriginBadge origin={run.record_origin} /></>}
      />

      <StateTrack run={run} events={events} />
      <Notice tone={notice?.tone}>{notice?.text}</Notice>

      {(run.failure_reason || run.review_status !== 'pending') && (
        <div className="outcomes">
          {run.failure_reason && <div className="outcome tone-t"><strong>{t('run.failureReason')}</strong><p>{run.failure_reason}</p></div>}
          {run.review_status !== 'pending' && (
            <div className={`outcome tone-${toneFor(run.review_status)}`}>
              <strong>{t('run.reviewed', { status: statusLabel(run.review_status, lang) })}</strong>
              <p>{run.review_note || t('run.noReviewNote')}</p>
              <span className="muted small">{formatDate(run.reviewed_at, lang)}</span>
            </div>
          )}
        </div>
      )}

      {showNext && <Section title={t('run.next')} className="next-step">{next}</Section>}

      <Tabs
        value={activeTab}
        onChange={setTab}
        tabs={[
          ...(metrics.length ? [{ key: 'metrics', label: t('run.tab.metrics'), count: metrics.length }] : []),
          { key: 'provenance', label: t('run.tab.provenance') },
          { key: 'files', label: t('run.tab.files'), count: (provenance.inputs?.length || 0) + (provenance.outputs?.length || 0) },
          { key: 'params', label: t('run.tab.params') },
          { key: 'events', label: t('run.tab.events'), count: events.length },
        ]}
      />

      {activeTab === 'metrics' && <MetricList metrics={metrics} />}
      {activeTab === 'provenance' && <Provenance run={run} provenance={provenance} />}
      {activeTab === 'files' && (
        <>
          <h3 className="sub">{t('run.inputs')}</h3>
          <FileTable files={provenance.inputs || []} roleField="input_role" emptyTitle={t('run.noInputs')} />
          <h3 className="sub">{t('run.outputs')}</h3>
          <FileTable files={provenance.outputs || []} roleField="output_role" emptyTitle={run.status === 'failed' ? t('run.failedNoOutputs') : t('run.noOutputs')} />
        </>
      )}
      {activeTab === 'params' && (
        <div className="split">
          <dl className="kv-grid">
            <KeyValue label={t('run.workflowVersion')}>{run.workflow_name} <span className="acc">{run.version}</span></KeyValue>
            <KeyValue label={t('run.started')}>{formatDate(run.started_at, lang)}</KeyValue>
            <KeyValue label={t('run.finished')}>{formatDate(run.finished_at, lang)}</KeyValue>
            <KeyValue label={t('runs.creator')}>{run.creator_name}</KeyValue>
            <KeyValue label={t('run.rowVersion')}>{run.row_version}</KeyValue>
          </dl>
          <div>
            <pre className="code">{prettyJson(run.parameters)}</pre>
            <p className="muted small">{t('run.paramsHint')}</p>
          </div>
        </div>
      )}
      {activeTab === 'events' && (!events.length ? <EmptyState title={t('run.noEvents')} /> : (
        <ol className="timeline">
          {events.map((event) => (
            <li key={event.status_event_id} className={`tone-${toneFor(event.to_status)}`}>
              <div className="timeline-head">
                <strong>{event.from_status ? `${statusLabel(event.from_status, lang)} → ${statusLabel(event.to_status, lang)}` : statusLabel(event.to_status, lang)}</strong>
                <time dateTime={event.event_at}>{formatDate(event.event_at, lang)}</time>
              </div>
              {event.note && <p>{event.note}</p>}
              <span className="cell-sub">{t('run.eventAppendOnly', { who: event.actor_name, id: event.status_event_id })}</span>
            </li>
          ))}
        </ol>
      ))}
    </>
  );
}
