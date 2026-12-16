import { useState } from 'react';
import { api } from '../api/client';
import useRequest from '../hooks/useRequest';
import { useI18n } from '../i18n';
import { ErrorState, LoadingState } from './UI';

/**
 * Pick samples the signed-in person may share (those in projects they own; all, for admins).
 * Samples already in `currentAccession` are shown but cannot be picked again.
 */
export default function SamplePicker({ selected, onChange, currentAccession }) {
  const { t } = useI18n();
  const [search, setSearch] = useState('');
  const [text, setText] = useState('');
  const [page, setPage] = useState(1);
  const { data, loading, error, reload } = useRequest(() => api.get('/samples', { search, page, page_size: 25 }), [search, page]);
  const rows = data?.data || [];
  const total = Number(data?.meta?.total || 0);
  const pages = Math.max(1, Math.ceil(total / 25));
  const picked = new Set(selected);
  const already = (row) => Boolean(currentAccession && row.projects?.includes(currentAccession));
  const pickable = rows.filter((row) => !already(row));
  const allOnPage = pickable.length > 0 && pickable.every((row) => picked.has(row.sample_id));

  const toggle = (id) => onChange(picked.has(id) ? selected.filter((item) => item !== id) : [...selected, id]);
  const togglePage = () => {
    const ids = pickable.map((row) => row.sample_id);
    onChange(allOnPage ? selected.filter((id) => !ids.includes(id)) : [...new Set([...selected, ...ids])]);
  };

  return (
    <div className="picker">
      <div className="picker-bar">
        {/* Not a <form>: the picker sits inside the project form, and nested forms would submit it. */}
        <div className="search" role="search">
          <input
            type="search"
            value={text}
            placeholder={t('projectNew.searchSamples')}
            aria-label={t('common.search')}
            onChange={(event) => setText(event.target.value)}
            onKeyDown={(event) => {
              if (event.key !== 'Enter') return;
              event.preventDefault();
              setSearch(text.trim());
              setPage(1);
            }}
          />
        </div>
        <span className="muted small">{t('projectNew.selected', { n: selected.length })}</span>
        {selected.length > 0 && <button type="button" className="btn btn-text btn-sm" onClick={() => onChange([])}>{t('projectNew.clear')}</button>}
      </div>
      {loading ? <LoadingState compact /> : error ? <ErrorState error={error} onRetry={reload} /> : !rows.length ? (
        <p className="muted small">{t('projectNew.noSamples')}</p>
      ) : (
        <div className="checklist picker-list">
          <label className="picker-all">
            <input type="checkbox" checked={allOnPage} disabled={!pickable.length} onChange={togglePage} />
            <span>{t('projectNew.pickPage')}</span>
            <span />
            <span />
          </label>
          {rows.map((row) => {
            const inProject = already(row);
            return (
              <label key={row.sample_id} className={`${picked.has(row.sample_id) ? 'on' : ''}${inProject ? ' off' : ''}`}>
                <input type="checkbox" disabled={inProject} checked={inProject || picked.has(row.sample_id)} onChange={() => toggle(row.sample_id)} />
                <span className="picker-name">
                  <span className="acc strong">{row.external_accession}</span>
                  <span className="muted small">{row.sample_alias}</span>
                </span>
                <em className="sci small">{row.scientific_name}</em>
                <span className="muted small acc">{inProject ? t('projectNew.alreadyIn') : row.projects?.join(' · ')}</span>
              </label>
            );
          })}
        </div>
      )}
      {pages > 1 && (
        <div className="picker-pages">
          <button type="button" className="btn btn-quiet btn-sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>{t('common.prev')}</button>
          <span className="muted small">{page} / {pages}</span>
          <button type="button" className="btn btn-quiet btn-sm" disabled={page >= pages} onClick={() => setPage(page + 1)}>{t('common.next')}</button>
        </div>
      )}
    </div>
  );
}
