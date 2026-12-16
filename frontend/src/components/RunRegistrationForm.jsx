import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api } from '../api/client';
import { translate, useI18n } from '../i18n';
import { formatBytes } from '../utils/format';
import { InlineError, LoadingState } from './UI';

async function getAllPages(path, params = {}) {
  const first = await api.get(path, { ...params, page: 1, page_size: 100 });
  const rows = [...(first.data || [])];
  const totalPages = Math.max(Number(first.meta?.total_pages) || 1, 1);
  if (totalPages > 1) {
    const responses = await Promise.all(Array.from({ length: totalPages - 1 }, (_, index) => api.get(path, { ...params, page: index + 2, page_size: 100 })));
    responses.forEach((response) => rows.push(...(response.data || [])));
  }
  return rows;
}

function schemaOf(workflow) {
  const definition = workflow?.definition_json || {};
  return {
    fields: definition.parameter_schema || {},
    required: definition.required || [],
    steps: definition.steps || [],
    defaults: definition.defaults || {},
    inputFormats: definition.input_formats || null,
  };
}

export function isExecutable(workflow) {
  return workflow?.record_origin === 'builtin_pipeline';
}

/** Built-in pipelines read local files in the formats they declare; simulated workflows accept anything. */
export function acceptsFile(workflow, file) {
  if (!workflow || !isExecutable(workflow)) return true;
  const { inputFormats } = schemaOf(workflow);
  return !file.is_remote && (!inputFormats || inputFormats.includes(String(file.file_format).toUpperCase()));
}

function initialValues(workflow) {
  const { fields, defaults } = schemaOf(workflow);
  return Object.fromEntries(Object.entries(fields).map(([key, rule]) => [
    key, defaults[key] != null ? String(defaults[key]) : rule.enum ? rule.enum[0] : '',
  ]));
}

/** Turn form strings into typed JSON; empty optional fields are omitted. */
export function buildParameters(workflow, values, lang = 'zh') {
  const { fields, required } = schemaOf(workflow);
  const result = {};
  Object.entries(fields).forEach(([key, rule]) => {
    const raw = values[key];
    if (raw === '' || raw == null) {
      if (required.includes(key)) throw new Error(translate(lang, 'register.paramRequired', { key }));
      return;
    }
    if (rule.type === 'integer') {
      const number = Number(raw);
      if (!Number.isInteger(number)) throw new Error(translate(lang, 'register.paramInteger', { key }));
      result[key] = number;
    } else if (rule.type === 'number') {
      const number = Number(raw);
      if (!Number.isFinite(number)) throw new Error(translate(lang, 'register.paramNumber', { key }));
      result[key] = number;
    } else {
      result[key] = String(raw).trim();
    }
  });
  return result;
}

export default function RunRegistrationForm({ projects, workflows, initialProjectId }) {
  const navigate = useNavigate();
  const { t, lang } = useI18n();
  const [projectId, setProjectId] = useState('');
  const [sampleId, setSampleId] = useState('');
  const [workflowId, setWorkflowId] = useState('');
  const [label, setLabel] = useState('');
  const [values, setValues] = useState({});
  const [samples, setSamples] = useState([]);
  const [files, setFiles] = useState([]);
  const [selectedFiles, setSelectedFiles] = useState([]);
  const [loadingSamples, setLoadingSamples] = useState(false);
  const [loadingFiles, setLoadingFiles] = useState(false);
  const [loadError, setLoadError] = useState(null);
  const [submitError, setSubmitError] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const workflow = workflows.find((item) => String(item.workflow_version_id) === String(workflowId));
  const { fields, required, inputFormats } = schemaOf(workflow);
  const executable = isExecutable(workflow);
  const builtin = workflows.filter(isExecutable);
  const simulated = workflows.filter((item) => !isExecutable(item));

  useEffect(() => {
    if (projectId || !projects.length) return;
    const preferred = projects.some((project) => String(project.project_id) === String(initialProjectId)) ? String(initialProjectId) : String(projects[0].project_id);
    setProjectId(preferred);
  }, [projects, initialProjectId, projectId]);

  useEffect(() => {
    let active = true;
    setSamples([]);
    setSampleId('');
    if (!projectId) return undefined;
    setLoadingSamples(true);
    setLoadError(null);
    getAllPages(`/projects/${projectId}/samples`)
      .then((rows) => { if (active) setSamples(rows); })
      .catch((error) => { if (active) setLoadError(error); })
      .finally(() => { if (active) setLoadingSamples(false); });
    return () => { active = false; };
  }, [projectId]);

  useEffect(() => {
    let active = true;
    setFiles([]);
    setSelectedFiles([]);
    if (!sampleId) return undefined;
    setLoadingFiles(true);
    setLoadError(null);
    getAllPages(`/samples/${sampleId}/files`)
      .then((rows) => {
        if (!active) return;
        setFiles(rows);
        // Pre-select the raw reads; this is what almost every run starts from.
        setSelectedFiles(rows.filter((file) => file.file_format === 'FASTQ').map((file) => file.file_id).slice(0, 20));
      })
      .catch((error) => { if (active) setLoadError(error); })
      .finally(() => { if (active) setLoadingFiles(false); });
    return () => { active = false; };
  }, [sampleId]);

  useEffect(() => { setValues(initialValues(workflow)); }, [workflow]);

  // Drop selections the chosen pipeline cannot read, and suggest the matching files.
  useEffect(() => {
    if (!workflow || !files.length) return;
    setSelectedFiles((current) => {
      const kept = current.filter((id) => acceptsFile(workflow, files.find((file) => file.file_id === id) || {}));
      if (kept.length || !executable) return kept;
      return files.filter((file) => acceptsFile(workflow, file)).map((file) => file.file_id).slice(0, 20);
    });
  }, [workflow, files, executable]);

  const sample = useMemo(() => samples.find((item) => String(item.sample_id) === String(sampleId)), [samples, sampleId]);

  useEffect(() => {
    if (sample && workflow && !label) setLabel(`${sample.external_accession}-${workflow.workflow_name}-${workflow.version}`);
  }, [sample, workflow, label]);

  const usableFiles = files.filter((file) => acceptsFile(workflow, file));

  function toggleFile(fileId) {
    setSelectedFiles((current) => (current.includes(fileId) ? current.filter((id) => id !== fileId) : [...current, fileId]));
  }

  async function submit(event) {
    event.preventDefault();
    setSubmitting(true);
    setSubmitError(null);
    try {
      const parameters = buildParameters(workflow, values, lang);
      const response = await api.post('/analysis-runs', {
        project_id: Number(projectId),
        sample_id: Number(sampleId),
        workflow_version_id: Number(workflowId),
        run_label: label.trim(),
        parameters,
        input_file_ids: selectedFiles.map(Number),
      });
      navigate(`/runs/${response.data.analysis_run_id}`);
    } catch (error) {
      setSubmitError(error);
    } finally {
      setSubmitting(false);
    }
  }

  if (!projects.length) return <p className="muted">{t('register.notAllowed')}</p>;

  const ready = projectId && sampleId && workflowId && label.trim() && selectedFiles.length > 0 && selectedFiles.length <= 20
    && selectedFiles.every((id) => acceptsFile(workflow, files.find((file) => file.file_id === id) || {}));
  const formats = inputFormats?.join(' / ');

  return (
    <form className="register" onSubmit={submit}>
      <ol className="steps">
        <li>
          <h3>{t('register.step.sample')}</h3>
          <div className="form-grid-2">
            <label className="field">
              <span>{t('register.project')}</span>
              <select required value={projectId} onChange={(event) => setProjectId(event.target.value)}>
                {projects.map((project) => <option key={project.project_id} value={project.project_id}>{project.accession}</option>)}
              </select>
            </label>
            <label className="field">
              <span>{t('register.sample')}</span>
              <select required disabled={loadingSamples} value={sampleId} onChange={(event) => { setSampleId(event.target.value); setLabel(''); }}>
                <option value="">{loadingSamples ? t('common.loading') : t('register.chooseSample', { n: samples.length })}</option>
                {samples.map((item) => <option key={item.sample_id} value={item.sample_id}>{item.external_accession}{item.sample_title ? ` · ${item.sample_title}` : ''}</option>)}
              </select>
            </label>
          </div>
          {sample?.qc_status === 'failed' && <p className="hint hint-t">{t('register.qcFailed')}</p>}
        </li>

        <li>
          <h3>{t('register.step.workflow')}</h3>
          <label className="field">
            <span>{t('register.workflow')}</span>
            <select required value={workflowId} onChange={(event) => { setWorkflowId(event.target.value); setLabel(''); }}>
              <option value="">{t('register.chooseWorkflow')}</option>
              <optgroup label={t('register.group.builtin')}>
                {builtin.map((item) => <option key={item.workflow_version_id} value={item.workflow_version_id}>{item.workflow_name} {item.version} ({schemaOf(item).inputFormats?.join('/')})</option>)}
              </optgroup>
              <optgroup label={t('register.group.simulated')}>
                {simulated.map((item) => <option key={item.workflow_version_id} value={item.workflow_version_id}>{item.workflow_name} {item.version}</option>)}
              </optgroup>
            </select>
          </label>
          {workflow && <p className={`hint ${executable ? 'hint-run' : 'hint-sim'}`}>{executable ? t('register.builtinHint') : t('register.simHint')}</p>}
          {workflow && Object.keys(fields).length > 0 && (
            <div className="form-grid-3">
              {Object.entries(fields).map(([key, rule]) => (
                <label className="field" key={key}>
                  <span className="acc">{key}{required.includes(key) ? '' : t('register.optional')}</span>
                  {rule.enum ? (
                    <select value={values[key] ?? ''} onChange={(event) => setValues({ ...values, [key]: event.target.value })}>
                      {rule.enum.map((option) => <option key={option} value={option}>{option}</option>)}
                    </select>
                  ) : (
                    <input
                      type={rule.type === 'integer' || rule.type === 'number' ? 'number' : 'text'}
                      required={required.includes(key)}
                      min={rule.minimum}
                      max={rule.maximum}
                      step={rule.type === 'integer' ? 1 : rule.type === 'number' ? 'any' : undefined}
                      value={values[key] ?? ''}
                      onChange={(event) => setValues({ ...values, [key]: event.target.value })}
                      placeholder={rule.minimum != null && rule.maximum != null ? `${rule.minimum}–${rule.maximum}` : ''}
                    />
                  )}
                </label>
              ))}
            </div>
          )}
        </li>

        <li>
          <h3>{t('register.step.inputs')} <span className="muted small">{t('register.selected', { n: selectedFiles.length })}</span></h3>
          {executable && <p className="muted small">{t('register.inputsBuiltin', { formats })}</p>}
          {loadingFiles ? <LoadingState compact /> : !sampleId ? <p className="muted small">{t('register.pickSampleFirst')}</p> : !files.length ? <p className="muted small">{t('register.noFiles')}</p> : (
            <div className="checklist">
              {executable && !usableFiles.length && <p className="hint hint-t">{t('register.noUsable', { formats })}</p>}
              {files.map((file) => (
                <label key={file.file_id} className={`${selectedFiles.includes(file.file_id) ? 'on' : ''}${acceptsFile(workflow, file) ? '' : ' off'}`}>
                  <input type="checkbox" disabled={!acceptsFile(workflow, file)} checked={selectedFiles.includes(file.file_id)} onChange={() => toggleFile(file.file_id)} />
                  <span className="file-name">{file.file_name}</span>
                  <span className="format">{file.file_format}</span>
                  <span className="muted small">{formatBytes(file.size_bytes)}</span>
                </label>
              ))}
            </div>
          )}
        </li>

        <li>
          <h3>{t('register.step.name')}</h3>
          <label className="field">
            <span>{t('register.name')}</span>
            <input required maxLength={150} value={label} onChange={(event) => setLabel(event.target.value)} />
          </label>
        </li>
      </ol>
      <InlineError error={loadError || submitError} />
      <div className="form-foot">
        <button className="btn btn-primary" type="submit" disabled={submitting || !ready}>{submitting ? t('register.submitting') : t('register.submit')}</button>
      </div>
    </form>
  );
}
