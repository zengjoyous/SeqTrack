import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { LANGUAGES, messages } from './messages';

const STORAGE_KEY = 'seqtrack_lang';

/** Look up a message and fill {placeholders}. Missing keys fall back to Chinese, then to the key. */
export function translate(lang, key, vars) {
  const text = messages[lang]?.[key] ?? messages.zh[key] ?? key;
  if (!vars) return text;
  return text.replace(/\{(\w+)\}/g, (match, name) => (vars[name] ?? match));
}

// Codes whose server message carries the useful detail (a line number, a field name).
const DETAILED = new Set([
  'INVALID_FILE_FORMAT', 'INVALID_FILE_NAME', 'INVALID_PARAMETER', 'INVALID_PARAMETERS', 'INVALID_RUN_INPUT',
  'INVALID_STATE_TRANSITION', 'INVALID_OUTPUTS', 'INVALID_OUTPUT_NAME', 'SAMPLE_NOT_SHAREABLE', 'UNKNOWN_OUTPUT_ROLE', 'RETRY_EXISTS', 'REQUIRED_OUTPUT_MISSING',
]);

/** Server messages are Chinese and precise; in English, use the translated code and keep the detail. */
export function errorText(lang, error) {
  if (!error) return '';
  const message = error.message || String(error);
  if (lang === 'zh' || !error.code) return message;
  const key = `error.${error.code}`;
  if (!messages.en[key]) return message;
  return DETAILED.has(error.code) ? `${messages.en[key]} (${message})` : messages.en[key];
}

function initialLanguage() {
  try {
    const saved = window.localStorage.getItem(STORAGE_KEY);
    if (LANGUAGES.includes(saved)) return saved;
  } catch { /* storage unavailable */ }
  return 'zh';
}

const I18nContext = createContext(null);

export function I18nProvider({ children }) {
  const [lang, setLangState] = useState(initialLanguage);

  useEffect(() => {
    document.documentElement.lang = lang === 'zh' ? 'zh-CN' : 'en';
    try { window.localStorage.setItem(STORAGE_KEY, lang); } catch { /* ignore */ }
  }, [lang]);

  const setLang = useCallback((next) => setLangState(LANGUAGES.includes(next) ? next : 'zh'), []);
  const toggle = useCallback(() => setLangState((current) => (current === 'zh' ? 'en' : 'zh')), []);
  const t = useCallback((key, vars) => translate(lang, key, vars), [lang]);
  const err = useCallback((error) => errorText(lang, error), [lang]);
  const value = useMemo(() => ({ lang, setLang, toggle, t, err }), [lang, setLang, toggle, t, err]);
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n() {
  const context = useContext(I18nContext);
  if (!context) throw new Error('useI18n must be used inside I18nProvider');
  return context;
}
