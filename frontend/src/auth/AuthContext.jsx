import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { api, clearToken, getToken, onUnauthorized, saveToken } from '../api/client';

const AuthContext = createContext(null);

/** The signed-in user, including system_role and per-project memberships from /auth/me. */
export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(Boolean(getToken()));
  const [authError, setAuthError] = useState(null);

  useEffect(() => onUnauthorized(() => {
    setUser(null);
    setLoading(false);
    setAuthError(null);
  }), []);

  const refresh = useCallback(async () => {
    const response = await api.get('/auth/me');
    setUser(response.data);
    return response.data;
  }, []);

  useEffect(() => {
    let active = true;
    if (!getToken()) {
      setLoading(false);
      return undefined;
    }
    api.get('/auth/me')
      .then((response) => { if (active) setUser(response.data); })
      .catch((error) => { if (active && error.status !== 401) setAuthError(error); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  const login = useCallback(async (username, password) => {
    setAuthError(null);
    const response = await api.post('/auth/login', { username, password });
    saveToken(response.data.token);
    return refresh();
  }, [refresh]);

  const logout = useCallback(() => {
    clearToken();
    setUser(null);
    setAuthError(null);
  }, []);

  const value = useMemo(() => ({ user, loading, authError, login, logout, refresh }), [user, loading, authError, login, logout, refresh]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) throw new Error('useAuth must be used inside AuthProvider');
  return context;
}
