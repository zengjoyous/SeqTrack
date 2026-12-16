import { useState } from 'react';
import { Navigate, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import { BaseMark, LanguageToggle } from '../components/AppShell';
import { InlineError } from '../components/UI';
import { useI18n } from '../i18n';

// The seeded demo lab (scripts/bootstrap.py). Usernames only; the password comes from .env.
const DEMO = [
  ['chenxiao', 'role.admin'],
  ['wangjh', 'role.owner'],
  ['limin', 'role.owner'],
  ['zhouting', 'role.maintainer'],
  ['liuyang', 'role.viewer'],
  ['zhaolei', 'role.viewer'],
];

const COPY = {
  zh: {
    headline: '每一份分析结果，都能追回到它的样本。',
    body: '记录样本、文库、测序、文件、流程版本和每一次分析尝试。失败的运行保留原样，重试另起一条记录。',
    chain: ['项目', '样本', '输入文件', '流程', '结果'],
    foot: 'BIO3514 数据库原理课程项目 P08',
  },
  en: {
    headline: 'Every analysis result, traceable to its sample.',
    body: 'Samples, libraries, sequencing runs, files, workflow versions and every analysis attempt. Failed runs stay as they were; a retry is a new record.',
    chain: ['Project', 'Sample', 'Input file', 'Workflow', 'Result'],
    foot: 'BIO3514 Database Systems course project P08',
  },
};
const CHAIN_IDS = ['PRJDB3559', 'SAMD00026864', 'R1.fastq.gz', 'fastq-qc 1.0.0', 'qc_summary.json'];

export default function LoginPage() {
  const { user, loading: authLoading, login, authError } = useAuth();
  const { t, lang } = useI18n();
  const navigate = useNavigate();
  const location = useLocation();
  const [credentials, setCredentials] = useState({ username: '', password: '' });
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);
  const copy = COPY[lang];

  if (!authLoading && user) return <Navigate to="/" replace />;

  async function handleSubmit(event) {
    event.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      await login(credentials.username.trim(), credentials.password);
      navigate(location.state?.from || '/', { replace: true });
    } catch (loginError) {
      setError(loginError);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="login">
      <section className="login-art">
        <div className="login-brand"><BaseMark size={28} /><span>SeqTrack</span></div>
        <div className="login-copy">
          <h1>{copy.headline}</h1>
          <p>{copy.body}</p>
        </div>
        <ol className="login-track">
          {copy.chain.map((kind, index) => (
            <li key={kind} className={index === copy.chain.length - 1 ? 'tone-a' : ''}>
              <span className="login-track-kind">{kind}</span>
              <span className="acc">{CHAIN_IDS[index]}</span>
            </li>
          ))}
        </ol>
        <p className="login-foot">{copy.foot}</p>
      </section>
      <section className="login-panel">
        <LanguageToggle className="login-lang" />
        <form className="login-form" onSubmit={handleSubmit}>
          <h2>{t('login.title')}</h2>
          <InlineError error={error || authError} />
          <label className="field">
            <span>{t('login.username')}</span>
            <input name="username" autoComplete="username" autoFocus required value={credentials.username} onChange={(event) => setCredentials({ ...credentials, username: event.target.value })} />
          </label>
          <label className="field">
            <span>{t('login.password')}</span>
            <input name="password" type="password" autoComplete="current-password" required value={credentials.password} onChange={(event) => setCredentials({ ...credentials, password: event.target.value })} />
          </label>
          <button className="btn btn-primary btn-block" type="submit" disabled={submitting || authLoading}>{submitting ? t('login.submitting') : t('login.submit')}</button>
        </form>
        <div className="demo-accounts">
          <h3>{t('login.demo')}</h3>
          <p className="muted small">{t('login.demoHint')}</p>
          <ul>
            {DEMO.map(([username, role]) => (
              <li key={username}>
                <button type="button" className="demo-account" onClick={() => setCredentials({ ...credentials, username })}>
                  <span className="acc">{username}</span><span className="muted small">{t(role)}</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      </section>
    </main>
  );
}
