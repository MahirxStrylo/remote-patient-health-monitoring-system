import { createContext, useContext, useState, useCallback, ReactNode, createElement } from 'react';
import { api } from '../services/api';
import type { DoctorUser, Patient } from '../types';

export type AuthRole = 'admin' | 'patient';

interface AuthContextValue {
  user: DoctorUser | null;
  patientUser: Patient | null;
  role: AuthRole | null;
  isLoading: boolean;
  login: (username: string, password: string) => Promise<void>;
  patientLogin: (patientId: string, pin: string) => Promise<void>;
  logout: () => void;
  isAuthenticated: boolean;
}

export const AuthContext = createContext<AuthContextValue | null>(null);

function readStoredJson<T>(key: string): T | null {
  try {
    const raw = localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : null;
  } catch {
    return null;
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<DoctorUser | null>(() => readStoredJson<DoctorUser>('user'));
  const [patientUser, setPatientUser] = useState<Patient | null>(() =>
    readStoredJson<Patient>('patient_user')
  );
  const [role, setRole] = useState<AuthRole | null>(() => {
    const storedRole = localStorage.getItem('auth_role') as AuthRole | null;
    if (storedRole === 'admin' || storedRole === 'patient') return storedRole;
    if (localStorage.getItem('patient_user')) return 'patient';
    if (localStorage.getItem('user')) return 'admin';
    return null;
  });
  const [isLoading, setIsLoading] = useState(false);

  const login = useCallback(async (username: string, password: string) => {
    setIsLoading(true);
    try {
      const token = await api.login({ username, password });
      localStorage.setItem('access_token', token.access_token);
      localStorage.setItem('auth_role', 'admin');
      localStorage.removeItem('patient_user');
      const me = await api.getMe();
      localStorage.setItem('user', JSON.stringify(me));
      setPatientUser(null);
      setUser(me);
      setRole('admin');
    } finally {
      setIsLoading(false);
    }
  }, []);

  const patientLogin = useCallback(async (patientId: string, pin: string) => {
    setIsLoading(true);
    try {
      const token = await api.patientLogin({ patient_id: patientId, pin });
      localStorage.setItem('access_token', token.access_token);
      localStorage.setItem('auth_role', 'patient');
      localStorage.removeItem('user');
      const me = await api.getPatientMe();
      localStorage.setItem('patient_user', JSON.stringify(me));
      setUser(null);
      setPatientUser(me);
      setRole('patient');
    } finally {
      setIsLoading(false);
    }
  }, []);

  const logout = useCallback(() => {
    localStorage.removeItem('access_token');
    localStorage.removeItem('auth_role');
    localStorage.removeItem('user');
    localStorage.removeItem('patient_user');
    setUser(null);
    setPatientUser(null);
    setRole(null);
  }, []);

  const isAuthenticated = Boolean(user || patientUser);

  return createElement(
    AuthContext.Provider,
    { value: { user, patientUser, role, isLoading, login, patientLogin, logout, isAuthenticated } },
    children
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be inside AuthProvider');
  return ctx;
}
