import { useState } from 'react';
import { downloadFile } from '../api/client';
import { useI18n } from '../i18n';
import { formatBytes, formatDate, originLabel } from '../utils/format';
import { updateSearchParams } from '../utils/query';
import FilePreview, { PREVIEWABLE } from './FilePreview';
import { EmptyState, FILE_FORMATS, InlineError, OriginBadge } from './UI';

const ORIGINS = ['public_ena', 'local_upload', 'local_pipeline', 'teaching_simulation'];

export function FileFilters({ searchParams, setSearchParams }) {
  const { t, lang } = useI18n();
  const set = (key, value) => setSearchParams(updateSearchParams(searchParams, { [key]: value }, { resetPage: true }));
  return (
    <div className="filterbar">
      <select aria-label={t('files.format')} value={searchParams.get('file_format') || ''} onChange={(event) => set('file_format', event.target.value)}>
        <option value="">{t('files.allFormats')}</option>
        {FILE_FORMATS.map((item) => <option key={item} value={item}>{item}</option>)}
      </select>
      <div className="segmented" role="group" aria-label={t('files.origin')}>
        {['', ...ORIGINS].map((value) => (
          <button key={value || 'all'} type="button" className={(searchParams.get('record_origin') || '') === value ? 'on' : ''} onClick={() => set('record_origin', value)}>
            {value ? originLabel(value, lang) : t('common.all')}
          </button>
        ))}
      </div>
    </div>
  );
}

/** Files: name, format, size, origin and who added it. Local files can be previewed and downloaded. */
export default function FileTable({ files = [], roleField, emptyTitle }) {
  const { t, lang } = useI18n();
  const [downloading, setDownloading] = useState(null);
  const [error, setError] = useState(null);
  const [previewing, setPreviewing] = useState(null);

  async function handleDownload(file) {
    setDownloading(file.file_id);
    setError(null);
    try {
      await downloadFile(file);
    } catch (downloadError) {
      setError(downloadError);
    } finally {
      setDownloading(null);
    }
  }

  if (!files.length) return <EmptyState title={emptyTitle || t('files.empty')} />;
  return (
    <>
      <InlineError error={error} />
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>{t('files.name')}</th>
              {roleField && <th>{t('files.role')}</th>}
              <th>{t('files.format')}</th>
              <th className="num">{t('files.size')}</th>
              <th>{t('files.origin')}</th>
              <th><span className="sr-only">{t('common.download')}</span></th>
            </tr>
          </thead>
          <tbody>
            {files.map((file) => (
              <tr key={`${file.file_id}-${file[roleField] || ''}`}>
                <td>
                  <span className="file-name">{file.file_name}</span>
                  <div className="cell-sub">
                    {file.uploaded_by_name
                      ? t('files.added', { who: file.uploaded_by_name, when: formatDate(file.created_at, lang) })
                      : t('files.registered', { when: formatDate(file.created_at, lang) })}
                  </div>
                </td>
                {roleField && <td><span className="acc">{file[roleField]}</span>{file.is_required && <span className="tag">{t('files.required')}</span>}</td>}
                <td><span className="format">{file.file_format}</span></td>
                <td className="num nowrap">{formatBytes(file.size_bytes)}</td>
                <td><OriginBadge origin={file.record_origin} /></td>
                <td className="actions">
                  {file.is_remote ? <span className="muted small" title={t('files.remoteHint')}>{t('files.remoteOnly')}</span> : (
                    <>
                      {PREVIEWABLE.has(String(file.file_format).toUpperCase()) && (
                        <button type="button" className="btn btn-quiet btn-sm" onClick={() => setPreviewing(file)}>{t('common.preview')}</button>
                      )}
                      <button type="button" className="btn btn-quiet btn-sm" disabled={downloading === file.file_id} onClick={() => handleDownload(file)}>
                        {downloading === file.file_id ? t('common.downloading') : t('common.download')}
                      </button>
                    </>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {previewing && <FilePreview file={previewing} onClose={() => setPreviewing(null)} />}
    </>
  );
}
