import { useEffect } from 'react';
import { useOutletContext } from 'react-router-dom';

/** Make the URL's project the current one and return it with the caller's role in it. */
export default function useProject(projectId) {
  const context = useOutletContext();
  const { selectProject, projects } = context;
  useEffect(() => {
    if (projectId) selectProject(String(projectId));
  }, [projectId, selectProject]);
  const project = projects.find((item) => String(item.project_id) === String(projectId));
  return { ...context, project, role: project?.role || null };
}
