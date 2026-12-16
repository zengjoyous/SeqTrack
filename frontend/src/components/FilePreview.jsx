import { useEffect, useRef } from 'react';
import { api } from '../api/client';
import useRequest from '../hooks/useRequest';
import { useI18n } from '../i18n';
import { formatCheckItems, shortHash } from '../utils/format';
import { ErrorState, LoadingState } from './UI';

export const PREVIEWABLE = new Set(['FASTQ', 'FASTA', 'SAM', 'BAM', 'VCF', 'BED', 'GTF', 'TSV', 'CSV', 'TXT', 'JSON', 'HTML']);

/** Modal with the file's checksum, format-check summary and first lines. */
export default function FilePreview({ file, onClose }) {
  const { t, lang } = useI18n();
  const dialog = useRef(null);
  const { data, loading, error, reload } = useRequest(() => api.get(`/files/${file.file_id}/preview`), [file.file_id]);
  const preview = data?.data;

  // No close() in a cleanup: the close event would unmount the preview (StrictMode runs effects twice).
  useEffect(() => {
    const node = dialog.current;
    if (node && !node.open) node.showModal?.();
  }, []);

  const check = preview?.format_check || file.format_check;
  return (
    <dialog ref={dialog} className="preview" onClose={onClose} onCancel={onClose} aria-labelledby="preview-title">
      <header className="preview-head">
        <div>
          <h2 id="preview-title" className="file-name">{file.file_name}</h2>
          <p className="muted small">
            {String(file.file_format).toUpperCase() === 'BAM' ? t('preview.bam') : t('preview.head')}
            {preview ? ` · ${t('preview.lines', { n: preview.lines.length })}${preview.truncated ? t('preview.truncated') : ''}` : ''}
          </p>
        </div>
        <button type="button" className="btn btn-quiet btn-sm" onClick={() => dialog.current?.close()}>{t('common.close')}</button>
      </header>
      <dl className="check-list">
        {formatCheckItems(check, lang).map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
        {file.checksum_value && <div><dt>{file.checksum_algorithm || t('files.checksum')}</dt><dd className="acc">{shortHash(file.checksum_value, 16)}</dd></div>}
      </dl>
      {loading ? <LoadingState compact /> : error ? <ErrorState error={error} onRetry={reload} /> : (
        <pre className="preview-text" tabIndex={0}>{preview?.lines.join('\n')}</pre>
      )}
    </dialog>
  );
}
