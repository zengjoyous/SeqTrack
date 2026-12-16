import { useI18n } from '../i18n';
import { formatNumber, originLabel, roleLabel, statusLabel } from '../utils/format';

// Status colours follow the IGV nucleotide convention used across genomics tools:
// A = green (done/passed), C = blue (in progress), G = amber (waiting for a person),
// T = red (failed). "n" is neutral.
const TONES = {
  succeeded: 'a', completed: 'a', passed: 'a', approved: 'a', imported: 'a', active: 'a',
  running: 'c',
  pending: 'g', warning: 'g',
  failed: 't', rejected: 't', inactive: 't',
};

export function toneFor(status) {
  return TONES[String(status || '').toLowerCase()] || 'n';
}

export function PageHeader({ context, title, subtitle, actions }) {
  return (
    <header className="page-header">
      <div className="page-header-text">
        {context && <div className="page-context">{context}</div>}
        <h1>{title}</h1>
        {subtitle && <p className="page-subtitle">{subtitle}</p>}
      </div>
      {actions && <div className="page-actions">{actions}</div>}
    </header>
  );
}

export function Section({ title, hint, action, children, className = '' }) {
  return (
    <section className={`section ${className}`}>
      {(title || action) && (
        <div className="section-head">
          <div>
            {title && <h2>{title}</h2>}
            {hint && <p className="hint-text">{hint}</p>}
          </div>
          {action}
        </div>
      )}
      {children}
    </section>
  );
}

export function Tabs({ tabs, value, onChange }) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map((tab) => (
        <button key={tab.key} type="button" role="tab" aria-selected={value === tab.key} className={value === tab.key ? 'on' : ''} onClick={() => onChange(tab.key)}>
          {tab.label}{tab.count != null && <span className="tab-count">{tab.count}</span>}
        </button>
      ))}
    </div>
  );
}

export function LoadingState({ label, compact = false }) {
  const { t } = useI18n();
  return (
    <div className={`state ${compact ? 'compact' : ''}`} role="status">
      <span className="spinner" aria-hidden="true" />
      <span>{label || t('common.loading')}</span>
    </div>
  );
}

export function ErrorState({ error, onRetry, title }) {
  const { t, err } = useI18n();
  return (
    <div className="state state-error" role="alert">
      <strong>{title || t('common.loadFailed')}</strong>
      <p>{err(error) || t('common.noMessage')}</p>
      {onRetry && <button type="button" className="btn btn-quiet btn-sm" onClick={onRetry}>{t('common.retry')}</button>}
    </div>
  );
}

export function EmptyState({ title, description, action }) {
  const { t } = useI18n();
  return (
    <div className="state state-empty">
      <strong>{title || t('common.empty')}</strong>
      {description && <p>{description}</p>}
      {action}
    </div>
  );
}

export function InlineError({ error }) {
  const { err } = useI18n();
  if (!error) return null;
  const details = Array.isArray(error.details) ? error.details : null;
  return (
    <div className="notice notice-error" role="alert">
      <span>{err(error)}</span>
      {details && <ul>{details.map((item) => <li key={item}>{item}</li>)}</ul>}
    </div>
  );
}

export function Notice({ children, tone = 'ok' }) {
  if (!children) return null;
  return <div className={`notice notice-${tone}`} role="status">{children}</div>;
}

export function StatusBadge({ status }) {
  const { lang } = useI18n();
  return (
    <span className={`badge tone-${toneFor(status)}`}>
      <span className="badge-dot" aria-hidden="true" />
      {statusLabel(status, lang)}
    </span>
  );
}

const ORIGIN_CLASS = {
  teaching_simulation: 'origin-sim',
  local_upload: 'origin-local',
  local_pipeline: 'origin-local',
  builtin_pipeline: 'origin-local',
  public_ena: 'origin-real',
};

export function OriginBadge({ origin }) {
  const { lang, t } = useI18n();
  const key = String(origin || '').toLowerCase();
  return <span className={`origin ${ORIGIN_CLASS[key] || 'origin-real'}`} title={t(`origin.${key}.hint`)}>{originLabel(origin, lang)}</span>;
}

export function RoleBadge({ role }) {
  const { lang, t } = useI18n();
  return <span className={`role role-${role || 'none'}`} title={role ? t(`role.${role}.can`) : ''}>{roleLabel(role, lang)}</span>;
}

export function Pagination({ meta, onPageChange }) {
  const { t, lang } = useI18n();
  const page = Number(meta?.page) || 1;
  const pages = Math.max(Number(meta?.total_pages) || 1, 1);
  const total = Number(meta?.total) || 0;
  if (total === 0 || pages === 1) return null;
  return (
    <nav className="pagination" aria-label={t('common.pagination')}>
      <span className="muted small">{t('common.total', { total: formatNumber(total, lang), page, pages })}</span>
      <div className="pagination-buttons">
        <button type="button" className="page-btn" disabled={page <= 1} onClick={() => onPageChange(page - 1)} aria-label={t('common.prev')}>‹</button>
        <span className="page-now">{page}</span>
        <button type="button" className="page-btn" disabled={page >= pages} onClick={() => onPageChange(page + 1)} aria-label={t('common.next')}>›</button>
      </div>
    </nav>
  );
}

export function KeyValue({ label, children }) {
  return <div className="kv"><dt>{label}</dt><dd>{children ?? '—'}</dd></div>;
}

export function Stat({ label, value, sub, to, LinkComponent }) {
  const body = (
    <>
      <span className="stat-label">{label}</span>
      <strong className="stat-value">{value}</strong>
      {sub && <span className="stat-sub">{sub}</span>}
    </>
  );
  return to && LinkComponent ? <LinkComponent className="stat stat-link" to={to}>{body}</LinkComponent> : <div className="stat">{body}</div>;
}

/** Horizontal proportional strip, e.g. the mix of run statuses. */
export function StatusStrip({ items, height = 8 }) {
  const { lang } = useI18n();
  const total = items.reduce((sum, item) => sum + (Number(item.count) || 0), 0);
  if (!total) return <div className="strip strip-empty" style={{ height }} />;
  return (
    <div className="strip" style={{ height }} role="img" aria-label={items.map((item) => `${statusLabel(item.status, lang)} ${item.count}`).join(', ')}>
      {items.filter((item) => Number(item.count) > 0).map((item) => (
        <span key={item.status} className={`strip-seg tone-${toneFor(item.status)}`} style={{ flexGrow: Number(item.count) }} title={`${statusLabel(item.status, lang)} ${item.count}`} />
      ))}
    </div>
  );
}

export const FILE_FORMATS = ['FASTQ', 'FASTA', 'SAM', 'BAM', 'CRAM', 'VCF', 'BED', 'GTF', 'TSV', 'CSV', 'HTML', 'TXT', 'JSON', 'OTHER'];

/** Extensions accepted by the upload endpoint (backend/app/formats.py). */
export const UPLOAD_ACCEPT = '.fastq,.fq,.fastq.gz,.fq.gz,.fasta,.fa,.fna,.fasta.gz,.fa.gz,.vcf,.vcf.gz,.sam,.bam,.bed,.bed.gz,.gtf,.gtf.gz,.tsv,.csv';
