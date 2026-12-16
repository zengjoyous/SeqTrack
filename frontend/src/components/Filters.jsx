import { useEffect, useState } from 'react';
import { useI18n } from '../i18n';
import { statusLabel } from '../utils/format';
import { toneFor } from './UI';

/** Segmented choice; the first option is "all". */
export function Segmented({ options, value, onChange, label }) {
  const { t, lang } = useI18n();
  return (
    <div className="segmented" role="group" aria-label={label}>
      {['', ...options].map((option) => (
        <button
          key={option || 'all'}
          type="button"
          className={`${value === option ? 'on' : ''} ${option ? `seg-${toneFor(option)}` : ''}`}
          aria-pressed={value === option}
          onClick={() => onChange(option)}
        >
          {option ? statusLabel(option, lang) : t('common.all')}
        </button>
      ))}
    </div>
  );
}

/** Search box that applies on Enter and stays in sync with the URL. */
export function SearchBox({ value, onSearch, placeholder }) {
  const { t } = useI18n();
  const [text, setText] = useState(value || '');
  useEffect(() => setText(value || ''), [value]);
  return (
    <form className="search" role="search" onSubmit={(event) => { event.preventDefault(); onSearch(text.trim()); }}>
      <input type="search" value={text} placeholder={placeholder} aria-label={t('common.search')} onChange={(event) => setText(event.target.value)} />
    </form>
  );
}
