// What each role may do. The backend enforces the same rules; the UI only hides
// controls a person cannot use.
//
//   system role  admin   : create/deactivate accounts, reset passwords, manage any project's members, create projects
//                pi      : create projects (becoming their owner)
//   project role owner   : review results, manage members, plus everything a maintainer does
//                maintainer: upload files, record QC, register/run/complete/fail/retry runs
//                viewer  : read, preview, download

const RANK = { viewer: 1, maintainer: 2, owner: 3 };

export function atLeast(role, required) {
  return (RANK[role] || 0) >= RANK[required];
}

export const canWrite = (role) => atLeast(role, 'maintainer');
export const canReview = (role) => atLeast(role, 'owner');
export const canManageMembers = (role, user) => atLeast(role, 'owner') || isAdmin(user);
export const isAdmin = (user) => user?.system_role === 'admin';
export const canCreateProjects = (user) => ['admin', 'pi'].includes(user?.system_role);

export function roleIn(user, projectId) {
  return user?.memberships?.find((item) => String(item.project_id) === String(projectId))?.role || null;
}

export function ownsAnyProject(user) {
  return Boolean(user?.memberships?.some((item) => item.role === 'owner'));
}

export function writableProjects(projects) {
  return projects.filter((project) => canWrite(project.role));
}
