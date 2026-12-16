import { useRef, useState } from 'react';
import { api } from '../api/client';
import { useI18n } from '../i18n';
import { formatBytes, formatCheckItems, shortHash } from '../utils/format';
import { InlineError, UPLOAD_ACCEPT } from './UI';

/** Upload one file into a project and link it to a sample. The server checks the real format first. */
export default function UploadPanel({ projectId, samples, fixedSample, onUploaded }) {
  const { t, lang } = useI18n();
  const input = useRef(null);
  const [file, setFile] = useState(null);
  const [sampleId, setSampleId] = useState(fixedSample?.sample_id ?? '');
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [result, setResult] = useState(null);

  function choose(next) {
    setFile(next || null);
    setError(null);
    setResult(null);
  }

  async function submit(event) {
    event.preventDefault();
    if (!file || !sampleId) return;
    setBusy(true);
    setError(null);
    try {
      const response = await api.upload(`/projects/${projectId}/uploads`, { file, sample_id: sampleId });
      setResult(response.data);
      setFile(null);
      if (input.current) input.current.value = '';
      onUploaded?.(response.data);
    } catch (failure) {
      // Nginx answers 413 with HTML before the request reaches the API.
      setError(failure?.status === 413 && failure.code !== 'FILE_TOO_LARGE' ? { message: t('upload.tooLarge') } : failure);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="upload" onSubmit={submit}>
      <label
        className={`dropzone${dragging ? ' is-over' : ''}${file ? ' has-file' : ''}`}
        onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => { event.preventDefault(); setDragging(false); choose(event.dataTransfer.files?.[0]); }}
      >
        <input ref={input} type="file" accept={UPLOAD_ACCEPT} className="sr-only" onChange={(event) => choose(event.target.files?.[0])} />
        {file
          ? <span className="dropzone-file"><strong>{file.name}</strong><span className="muted">{formatBytes(file.size)}</span></span>
          : <strong>{t('upload.drop')}</strong>}
        <span className="muted small">{t('upload.formats')}</span>
      </label>
      <div className="upload-row">
        {fixedSample ? (
          <span className="muted small">{t('upload.sample')} <span className="acc">{fixedSample.external_accession}</span></span>
        ) : (
          <select aria-label={t('upload.sample')} value={sampleId} onChange={(event) => setSampleId(event.target.value)} required>
            <option value="">{t('upload.chooseSample')}</option>
            {(samples || []).map((sample) => (
              <option key={sample.sample_id} value={sample.sample_id}>{sample.external_accession}{sample.sample_title ? ` · ${sample.sample_title}` : ''}</option>
            ))}
          </select>
        )}
        <button type="submit" className="btn btn-primary" disabled={!file || !sampleId || busy}>{busy ? t('upload.busy') : t('upload.submit')}</button>
      </div>
      <p className="muted small">{t('upload.rule')}</p>
      <InlineError error={error} />
      {result && (
        <div className="upload-result" role="status">
          <p>{t('upload.done', { name: result.file_name, id: result.file_id })}</p>
          <dl className="check-list">
            {formatCheckItems(result.format_check, lang).map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
            <div><dt>SHA-256</dt><dd className="acc">{shortHash(result.checksum_value, 16)}</dd></div>
          </dl>
        </div>
      )}
    </form>
  );
}
