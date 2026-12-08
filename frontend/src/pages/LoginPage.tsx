import { useState, FormEvent, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { Activity, Eye, EyeOff, AlertCircle, Shield, KeyRound, Sun, Moon, User, Stethoscope } from 'lucide-react';
import { useAuth } from '../hooks/useAuth';
import { useTheme } from '../hooks/useTheme';

export default function LoginPage() {
  const [portalTab, setPortalTab] = useState<'admin' | 'patient'>('admin');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [patientId, setPatientId] = useState('');
  const [pin, setPin] = useState('');
  const [showSecret, setShowSecret] = useState(false);
  const [error, setError] = useState('');

  const { login, patientLogin, isLoading, isAuthenticated, role } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const navigate = useNavigate();

  useEffect(() => {
    if (isAuthenticated) {
      navigate(role === 'patient' ? '/patient-portal' : '/dashboard', { replace: true });
    }
  }, [isAuthenticated, role, navigate]);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    try {
      if (portalTab === 'admin') {
        await login(username, password);
        navigate('/dashboard', { replace: true });
      } else {
        await patientLogin(patientId, pin);
        navigate('/patient-portal', { replace: true });
      }
    } catch (err: any) {
      const detail = err?.response?.data?.detail;
      if (typeof detail === 'string' && detail.trim()) {
        setError(detail);
      } else {
        setError(
          portalTab === 'admin'
            ? 'Authentication failed. Please verify clinician credentials.'
            : 'Invalid Patient ID or Portal PIN.'
        );
      }
    }
  };

  const fillDemoCredentials = () => {
    setUsername('admin');
    setPassword('admin1029');
    setError('');
  };

  return (
    <div className="min-h-screen bg-canvas text-clinical-text flex flex-col justify-center items-center p-4 relative font-sans">
      <button
        type="button"
        onClick={toggleTheme}
        className="absolute top-4 right-4 p-2 rounded-lg bg-surface hover:bg-recessed border border-clinical-border text-clinical-muted hover:text-clinical-text transition-colors"
        title={`Switch to ${theme === 'dark' ? 'Swiss Clinical Light' : 'True Obsidian Dark'} Theme`}
        aria-label="Toggle theme"
      >
        {theme === 'dark' ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
      </button>

      <div className="w-full max-w-md space-y-6">
        {/* Brand & Platform Header */}
        <div className="text-center space-y-2">
          <div className="inline-flex items-center justify-center w-12 h-12 bg-surface border border-clinical-border rounded-xl mb-1">
            <Activity className="w-6 h-6 text-clinical-accent" />
          </div>
          <h1 className="text-2xl font-bold tracking-tight text-clinical-text">
            HealthMonitor Portal
          </h1>
          <p className="text-clinical-muted text-xs max-w-xs mx-auto">
            Remote Patient Physiological Telemetry &amp; Bidirectional Clinical Directive Console
          </p>
        </div>

        {/* Authentication Card */}
        <div className="card">
          {/* Two-Tab Role Switcher */}
          <div className="grid grid-cols-2 gap-1 p-1 rounded-lg bg-recessed border border-clinical-border mb-5">
            <button
              type="button"
              onClick={() => {
                setPortalTab('admin');
                setError('');
                setShowSecret(false);
              }}
              className={`flex items-center justify-center gap-1.5 py-2 px-3 rounded-md text-xs font-semibold transition-colors ${
                portalTab === 'admin'
                  ? 'bg-surface text-clinical-text border border-clinical-border'
                  : 'text-clinical-muted hover:text-clinical-text border border-transparent'
              }`}
            >
              <Stethoscope className="w-3.5 h-3.5" />
              Doctor / Admin
            </button>
            <button
              type="button"
              onClick={() => {
                setPortalTab('patient');
                setError('');
                setShowSecret(false);
              }}
              className={`flex items-center justify-center gap-1.5 py-2 px-3 rounded-md text-xs font-semibold transition-colors ${
                portalTab === 'patient'
                  ? 'bg-surface text-clinical-text border border-clinical-border'
                  : 'text-clinical-muted hover:text-clinical-text border border-transparent'
              }`}
            >
              <User className="w-3.5 h-3.5" />
              Patient Portal
            </button>
          </div>

          <div className="flex items-center justify-between pb-3 mb-4 border-b border-clinical-border">
            <h2 className="text-clinical-text font-semibold text-sm flex items-center gap-2">
              <KeyRound className="w-4 h-4 text-clinical-muted" />
              {portalTab === 'admin' ? 'Clinician Authentication' : 'Patient Portal Sign-In'}
            </h2>
            <span className="badge-green font-mono text-[11px]">
              JWT Secured
            </span>
          </div>

          {error && (
            <div className="flex items-center gap-2.5 bg-clinical-critical-bg border border-[var(--status-crit-border)] text-clinical-critical rounded-lg p-3 mb-4 text-xs">
              <AlertCircle className="w-4 h-4 flex-shrink-0" />
              <span>{error}</span>
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-4">
            {portalTab === 'admin' ? (
              <>
                <div>
                  <label className="label">Clinician Username</label>
                  <input
                    type="text"
                    className="input"
                    placeholder="e.g. admin"
                    value={username}
                    onChange={e => setUsername(e.target.value)}
                    autoComplete="username"
                    required
                  />
                </div>

                <div>
                  <label className="label">Access Password</label>
                  <div className="relative">
                    <input
                      type={showSecret ? 'text' : 'password'}
                      className="input pr-10"
                      placeholder="••••••••••••"
                      value={password}
                      onChange={e => setPassword(e.target.value)}
                      autoComplete="current-password"
                      required
                    />
                    <button
                      type="button"
                      onClick={() => setShowSecret(v => !v)}
                      className="absolute right-3 top-1/2 -translate-y-1/2 text-clinical-muted hover:text-clinical-text p-1"
                    >
                      {showSecret ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                    </button>
                  </div>
                </div>
              </>
            ) : (
              <>
                <div>
                  <label className="label">Patient ID</label>
                  <input
                    type="text"
                    className="input font-mono uppercase tabular-nums"
                    placeholder="e.g. P001"
                    value={patientId}
                    onChange={e => setPatientId(e.target.value)}
                    autoComplete="username"
                    required
                  />
                </div>

                <div>
                  <label className="label">Portal PIN</label>
                  <div className="relative">
                    <input
                      type={showSecret ? 'text' : 'password'}
                      className="input pr-10 font-mono tabular-nums"
                      placeholder="Enter 4–8 character PIN"
                      value={pin}
                      onChange={e => setPin(e.target.value)}
                      autoComplete="current-password"
                      required
                    />
                    <button
                      type="button"
                      onClick={() => setShowSecret(v => !v)}
                      className="absolute right-3 top-1/2 -translate-y-1/2 text-clinical-muted hover:text-clinical-text p-1"
                    >
                      {showSecret ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                    </button>
                  </div>
                </div>
              </>
            )}

            <button
              type="submit"
              disabled={isLoading}
              className="btn-primary w-full py-2.5 text-sm font-semibold"
            >
              {isLoading ? (
                <span className="flex items-center gap-2">
                  <Activity className="w-4 h-4 animate-spin" />
                  Verifying Session…
                </span>
              ) : portalTab === 'admin' ? (
                'Access Clinical Dashboard'
              ) : (
                'View My Health Portal'
              )}
            </button>
          </form>

          {portalTab === 'admin' ? (
            <div className="mt-5 pt-4 border-t border-clinical-border flex items-center justify-between text-xs">
              <span className="text-clinical-muted">Evaluation Demo:</span>
              <button
                type="button"
                onClick={fillDemoCredentials}
                className="btn-secondary text-xs py-1 px-2.5"
              >
                Fill <span className="font-mono">admin / admin1029</span>
              </button>
            </div>
          ) : (
            <div className="mt-5 pt-4 border-t border-clinical-border text-[11px] text-clinical-muted">
              Your clinician sets your Portal PIN in the clinic registry. Patients can view only their own telemetry, ECG sessions, prescriptions, and messages.
            </div>
          )}
        </div>

        {/* Security / Research Footer */}
        <div className="text-center space-y-1">
          <div className="flex items-center justify-center gap-1.5 text-clinical-muted text-xs">
            <Shield className="w-3.5 h-3.5" />
            End-to-End Cryptographic Ingestion &amp; Role-Scoped Access
          </div>
          <p className="text-[11px] text-clinical-muted">
            University Research Prototype · Rural Telehealth Network (2G GPRS + SMS)
          </p>
        </div>
      </div>
    </div>
  );
}
