import { Navigate, Outlet, Route, Routes, useLocation } from 'react-router-dom';
import AppShell from './components/AppShell';
import { LoadingState } from './components/UI';
import { useAuth } from './auth/AuthContext';
import AdminUsersPage from './pages/AdminUsersPage';
import FilesPage from './pages/FilesPage';
import ImportsPage from './pages/ImportsPage';
import LoginPage from './pages/LoginPage';
import OverviewPage from './pages/OverviewPage';
import ProjectMembersPage from './pages/ProjectMembersPage';
import ProjectNewPage from './pages/ProjectNewPage';
import ReviewsPage from './pages/ReviewsPage';
import RunDetailPage from './pages/RunDetailPage';
import RunNewPage from './pages/RunNewPage';
import RunsPage from './pages/RunsPage';
import SampleDetailPage from './pages/SampleDetailPage';
import SamplesPage from './pages/SamplesPage';

function RequireAuth() {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return <div className="boot"><LoadingState /></div>;
  if (!user) return <Navigate to="/login" replace state={{ from: `${location.pathname}${location.search}` }} />;
  return <Outlet />;
}

/** "/" goes to the last project used, or the first one the user can see. */
function Home() {
  const { user } = useAuth();
  const saved = window.localStorage.getItem('seqtrack_project_id');
  const ids = (user?.memberships || []).map((item) => String(item.project_id));
  const target = ids.includes(saved) ? saved : ids[0];
  return target ? <Navigate to={`/projects/${target}`} replace /> : <Navigate to="/imports" replace />;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<RequireAuth />}>
        <Route element={<AppShell />}>
          <Route index element={<Home />} />
          <Route path="/projects" element={<Home />} />
          <Route path="/projects/new" element={<ProjectNewPage />} />
          <Route path="/projects/:projectId" element={<OverviewPage />} />
          <Route path="/projects/:projectId/samples" element={<SamplesPage />} />
          <Route path="/projects/:projectId/files" element={<FilesPage />} />
          <Route path="/projects/:projectId/runs" element={<RunsPage />} />
          <Route path="/projects/:projectId/runs/new" element={<RunNewPage />} />
          <Route path="/projects/:projectId/members" element={<ProjectMembersPage />} />
          <Route path="/samples/:sampleId" element={<SampleDetailPage />} />
          <Route path="/runs/:runId" element={<RunDetailPage />} />
          <Route path="/reviews" element={<ReviewsPage />} />
          <Route path="/admin/users" element={<AdminUsersPage />} />
          <Route path="/imports" element={<ImportsPage />} />
        </Route>
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
