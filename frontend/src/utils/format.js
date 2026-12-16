import { translate } from '../i18n';

const LOCALES = { zh: 'zh-CN', en: 'en-GB' };

export function formatBytes(value) {
  if (value == null || value === '') return '—';
  const bytes = Number(value);
  if (!Number.isFinite(bytes) || bytes < 0) return '—';
  if (bytes === 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB', 'PB'];
  const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  const amount = bytes / 1024 ** index;
  return `${amount.toFixed(index === 0 || amount >= 100 ? 0 : amount >= 10 ? 1 : 2)} ${units[index]}`;
}

const DATE_ONLY = /^\d{4}(-\d{2}){0,2}$/;

// Date-only values (ENA collection_date / first_public) are shown verbatim:
// parsing "2014-05-01" as a Date would read it as UTC midnight and shift it
// back a day for users west of UTC.
export function formatDay(value) {
  if (!value) return '—';
  return String(value);
}

export function formatDate(value, lang = 'zh', includeTime = true) {
  if (!value) return '—';
  if (DATE_ONLY.test(String(value))) return String(value);
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return new Intl.DateTimeFormat(LOCALES[lang] || LOCALES.zh, {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    ...(includeTime ? { hour: '2-digit', minute: '2-digit', hour12: false } : {}),
  }).format(date);
}

export function formatNumber(value, lang = 'zh', digits = 3) {
  const number = Number(value);
  return Number.isFinite(number)
    ? new Intl.NumberFormat(LOCALES[lang] || LOCALES.zh, { maximumFractionDigits: digits }).format(number)
    : '0';
}

export function percent(part, whole) {
  return whole ? Math.round((Number(part) / Number(whole)) * 100) : null;
}

export function prettyJson(value) {
  if (value == null || value === '') return '{}';
  if (typeof value === 'string') {
    try {
      return JSON.stringify(JSON.parse(value), null, 2);
    } catch {
      return value;
    }
  }
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

/** Unknown statuses are shown as-is so protocol mistakes stay visible. */
export function statusLabel(value, lang = 'zh') {
  if (value == null || value === '') return translate(lang, 'status.unset');
  const key = `status.${String(value).toLowerCase()}`;
  const text = translate(lang, key);
  return text === key ? String(value) : text;
}

export function originLabel(value, lang = 'zh') {
  if (!value) return translate(lang, 'origin.unknown');
  const key = `origin.${String(value).toLowerCase()}`;
  const text = translate(lang, key);
  return text === key ? String(value) : text;
}

export function roleLabel(role, lang = 'zh') {
  return translate(lang, `role.${role || 'none'}`);
}

export function metricLabel(name, lang = 'zh') {
  const key = `metric.${name}`;
  const text = translate(lang, key);
  return text === key ? name : text;
}

const CHECK_FIELDS = [
  'records', 'bases', 'min_length', 'max_length', 'samples', 'contigs', 'references',
  'header_lines', 'header_bytes', 'columns', 'numeric_columns', 'genes',
];

/** Turn a backend format_check object into short readable pairs. */
export function formatCheckItems(check, lang = 'zh') {
  if (!check || typeof check !== 'object') return [];
  const items = [];
  if (check.format) items.push([translate(lang, 'check.format'), `${check.format}${check.compressed ? ' · gzip' : ''}`]);
  CHECK_FIELDS.forEach((field) => {
    if (check[field] != null) items.push([translate(lang, `check.${field}`), formatNumber(check[field], lang)]);
  });
  if (check.is_count_matrix) items.push([translate(lang, 'check.recognisedAs'), translate(lang, 'check.countMatrix')]);
  return items;
}

export function shortHash(value, length = 12) {
  if (!value) return '—';
  const text = String(value);
  return text.length > length ? `${text.slice(0, length)}…` : text;
}
