import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { api } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { canCreateProjects, isAdmin, ownsAnyProject } from '../auth/permissions';
import useRequest from '../hooks/useRequest';
import { useI18n } from '../i18n';
import { formatNumber, percent } from '../utils/format';
import { RoleBadge, StatusStrip } from './UI';

const STORAGE_KEY = 'seqtrack_project_id';
const STATUS_ORDER = ['created', 'running', 'succeeded', 'failed'];

export function BaseMark({ size = 22 }) {
  // Four bars in the A/C/G/T colours used by genome browsers.
  return (
    <svg className="base-mark" width={size} height={size} viewBox="0 0 24 24" aria-hidden="true">
      <rect x="2" y="9" width="4" height="13" rx="1.5" className="fill-a" />
      <rect x="8" y="3" width="4" height="19" rx="1.5" className="fill-c" />
      <rect x="14" y="12" width="4" height="10" rx="1.5" className="fill-g" />
      <rect x="20" y="6" width="2.5" height="16" rx="1.25" className="fill-t" />
    </svg>
  );
}

export function LanguageToggle({ className = '' }) {
  const { t, toggle } = useI18n();
  return (
    <button type="button" className={`lang-toggle ${className}`} onClick={toggle} aria-label={t('lang.label')}>
      {t('lang.switch')}
    </button>
  );
}

/** Small live summary of the current project, under the navigation. */
function ProjectPulse({ project, stats }) {
  const { t, lang } = useI18n();
  if (!project || !stats) return null;
  const counts = STATUS_ORDER.map((status) => ({ status, count: Number(stats.status_counts?.find((item) => item.status === status)?.count || 0) }));
  const total = counts.reduce((sum, item) => sum + item.count, 0);
  const succeeded = counts[2].count;
  const finished = succeeded + counts[3].count;
  const rate = percent(succeeded, finished);
  return (
    <div className="pulse">
      <div className="pulse-row">
        <Link to={`/projects/${project.project_id}/runs`}>{t('overview.runs')}</Link>
        <strong>{formatNumber(total, lang)}</strong>
      </div>
      <StatusStrip items={counts} height={6} />
      <div className="pulse-row muted small">
        <span>{t('overview.successRate')}</span>
        <span>{rate == null ? '—' : `${rate}%`}</span>
      </div>
    </div>
  );
}

export default function AppShell() {
  const { user, logout } = useAuth();
  const { t } = useI18n();
  const location = useLocation();
  const navigate = useNavigate();
  const { data, loading, error, reload } = useRequest(() => api.get('/projects'), [user?.user_id]);
  const projects = useMemo(() => data?.data || [], [data]);
  const [selectedProjectId, setSelectedProjectId] = useState(() => window.localStorage.getItem(STORAGE_KEY) || '');
  const [menuOpen, setMenuOpen] = useState(false);
  const stats = useRequest(() => (selectedProjectId ? api.get(`/projects/${selectedProjectId}/stats`) : Promise.resolve(null)), [selectedProjectId]);
  const reviewQueue = useRequest(() => (ownsAnyProject(user) ? api.get('/analysis-runs', { review_queue: 1, page_size: 1 }) : Promise.resolve(null)), [user?.user_id, location.pathname]);

  const selectProject = useCallback((projectId) => setSelectedProjectId(projectId ? String(projectId) : ''), []);

  useEffect(() => {
    if (selectedProjectId) window.localStorage.setItem(STORAGE_KEY, selectedProjectId);
  }, [selectedProjectId]);

  useEffect(() => {
    if (!projects.length) return;
    // A project named in the URL wins even before the list has caught up with it
    // (for example right after a PI creates one); otherwise fall back to the first project.
    const inUrl = location.pathname.match(/^\/projects\/(\d+)/)?.[1];
    if (inUrl && inUrl === selectedProjectId) return;
    if (!projects.some((project) => String(project.project_id) === selectedProjectId)) {
      setSelectedProjectId(String(projects[0].project_id));
    }
  }, [projects, selectedProjectId, location.pathname]);

  useEffect(() => setMenuOpen(false), [location.pathname]);

  const project = projects.find((item) => String(item.project_id) === String(selectedProjectId));
  const refreshAll = useCallback(() => { reload(); stats.reload(); reviewQueue.reload(); }, [reload, stats.reload, reviewQueue.reload]); // eslint-disable-line react-hooks/exhaustive-deps
  const context = useMemo(() => ({
    projects, projectsLoading: loading, reloadProjects: refreshAll,
    selectedProjectId, project, selectProject, stats: stats.data?.data,
  }), [projects, loading, refreshAll, selectedProjectId, project, selectProject, stats.data]);

  function changeProject(projectId) {
    selectProject(projectId);
    // Stay on the same section (samples, files, runs, members) of the new project.
    const section = location.pathname.match(/^\/projects\/\d+(\/[a-z]+)/)?.[1] || '';
    navigate(`/projects/${projectId}${section}`);
  }

  const pid = selectedProjectId;
  const reviewCount = Number(reviewQueue.data?.meta?.total || 0);
  const projectItems = pid ? [
    { to: `/projects/${pid}`, match: new RegExp(`^/projects/${pid}$`), label: t('nav.overview') },
    { to: `/projects/${pid}/samples`, match: /^\/(projects\/\d+\/samples|samples\/)/, label: t('nav.samples') },
    { to: `/projects/${pid}/files`, match: /^\/projects\/\d+\/files/, label: t('nav.files') },
    { to: `/projects/${pid}/runs`, match: /^\/(projects\/\d+\/runs|runs\/)/, label: t('nav.runs') },
    { to: `/projects/${pid}/members`, match: /^\/projects\/\d+\/members/, label: t('nav.members') },
  ] : [];
  const labItems = [
    ...(ownsAnyProject(user) ? [{ to: '/reviews', match: /^\/reviews/, label: t('nav.reviews'), count: reviewCount }] : []),
    ...(canCreateProjects(user) ? [{ to: '/projects/new', match: /^\/projects\/new/, label: t('nav.newProject') }] : []),
    ...(isAdmin(user) ? [{ to: '/admin/users', match: /^\/admin/, label: t('nav.users') }] : []),
    { to: '/imports', match: /^\/imports/, label: t('nav.imports') },
  ];

  function renderItem(item) {
    const active = item.match.test(location.pathname);
    return (
      <NavLink key={item.to} to={item.to} className={() => `nav-item ${active ? 'active' : ''}`} aria-current={active ? 'page' : undefined}>
        <span>{item.label}</span>
        {item.count > 0 && <span className="nav-count">{item.count}</span>}
      </NavLink>
    );
  }

  return (
    <div className={`shell ${menuOpen ? 'menu-open' : ''}`}>
      <a className="skip-link" href="#main">{t('nav.skip')}</a>
      <aside className="rail">
        <div className="rail-top">
          <Link to={pid ? `/projects/${pid}` : '/'} className="brand"><BaseMark /><span>SeqTrack</span></Link>
          <button type="button" className="menu-toggle" aria-expanded={menuOpen} aria-controls="rail-body" onClick={() => setMenuOpen((open) => !open)}>
            <span className="menu-icon" aria-hidden="true"><i /><i /></span>
            <span className="sr-only">{menuOpen ? t('nav.menuClose') : t('nav.menuOpen')}</span>
          </button>
        </div>
        <div className="rail-body" id="rail-body">
          <div className="project-switch">
            <label htmlFor="global-project" className="rail-label">{t('nav.project')}</label>
            <select id="global-project" value={selectedProjectId} onChange={(event) => changeProject(event.target.value)} disabled={!projects.length}>
              {!projects.length && <option value="">{loading ? t('common.loading') : t('nav.noProjects')}</option>}
              {projects.map((item) => <option key={item.project_id} value={item.project_id}>{item.record_origin === 'lab_project' ? `${item.accession} · ${item.title}` : item.accession}</option>)}
            </select>
            {project && <RoleBadge role={project.role} />}
          </div>
          <nav className="nav" aria-label={t('nav.main')}>
            {projectItems.map(renderItem)}
            <div className="rail-label nav-label">{t('nav.section.lab')}</div>
            {labItems.map(renderItem)}
          </nav>
          <ProjectPulse project={project} stats={stats.data?.data} />
          <div className="rail-user">
            <span className="avatar" aria-hidden="true">{(user?.display_name || user?.username || '?').slice(0, 1)}</span>
            <span className="rail-user-meta">
              <strong>{user?.display_name}</strong>
              <span>{isAdmin(user) ? t('role.admin') : user?.lab_title || user?.username}</span>
            </span>
            <LanguageToggle />
            <button type="button" className="btn btn-text btn-sm" onClick={logout}>{t('nav.logout')}</button>
          </div>
        </div>
      </aside>
      <main id="main" className="main">
        {error && (
          <div className="notice notice-error">
            <span>{error.message}</span>
            <button type="button" className="btn btn-quiet btn-sm" onClick={reload}>{t('common.retry')}</button>
          </div>
        )}
        <Outlet context={context} />
      </main>
    </div>
  );
}
