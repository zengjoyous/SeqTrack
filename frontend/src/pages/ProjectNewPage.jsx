import { useState } from 'react';
import { Navigate, useNavigate, useOutletContext } from 'react-router-dom';
import { api } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { canCreateProjects } from '../auth/permissions';
import SamplePicker from '../components/SamplePicker';
import { InlineError, PageHeader } from '../components/UI';
import { useI18n } from '../i18n';

/** PIs and admins open a lab project; they become its owner and can bring in samples they own. */
export default function ProjectNewPage() {
  const { user, refresh } = useAuth();
  const { reloadProjects, selectProject } = useOutletContext();
  const { t } = useI18n();
  const navigate = useNavigate();
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [sampleIds, setSampleIds] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  if (user && !canCreateProjects(user)) return <Navigate to="/" replace />;

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const response = await api.post('/projects', { title, description: description || null, sample_ids: sampleIds });
      await refresh();
      reloadProjects();
      selectProject(response.data.project_id);
      navigate(`/projects/${response.data.project_id}`, { state: { created: response.data.accession } });
    } catch (createError) {
      setError(createError);
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader title={t('projectNew.title')} subtitle={t('projectNew.subtitle')} />
      <form className="register" onSubmit={submit}>
        <ol className="steps">
          <li>
            <h3>{t('projectNew.about')}</h3>
            <div className="form-grid-2">
              <label className="field"><span>{t('projectNew.name')}</span><input required maxLength={200} value={title} placeholder={t('projectNew.namePlaceholder')} onChange={(event) => setTitle(event.target.value)} /></label>
              <label className="field"><span>{t('projectNew.accession')}</span><input disabled value={t('projectNew.accessionAuto')} /></label>
            </div>
            <label className="field"><span>{t('projectNew.description')}</span><textarea rows={3} maxLength={2000} value={description} placeholder={t('projectNew.descriptionPlaceholder')} onChange={(event) => setDescription(event.target.value)} /></label>
          </li>
          <li>
            <h3>{t('projectNew.samples')}</h3>
            <p className="muted small">{t('projectNew.samplesHint')}</p>
            <SamplePicker selected={sampleIds} onChange={setSampleIds} />
          </li>
        </ol>
        <InlineError error={error} />
        <div className="form-foot">
          <span className="muted small">{t('projectNew.ownerNote')}</span>
          <button className="btn btn-primary" type="submit" disabled={busy || !title.trim()}>{busy ? t('common.saving') : t('projectNew.create')}</button>
        </div>
      </form>
    </>
  );
}
