import { useState, FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { Activity, Eye, EyeOff, AlertCircle, Shield, KeyRound, Sun, Moon } from 'lucide-react';
import { useAuth } from '../hooks/useAuth';
import { useTheme } from '../hooks/useTheme';

export default function LoginPage() {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [showPwd, setShowPwd] = useState(false);
  const [error, setError] = useState('');
  const { login, isLoading, isAuthenticated } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const navigate = useNavigate();

  if (isAuthenticated) {
    navigate('/dashboard', { replace: true });
    return null;
  }

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    try {
      await login(username, password);
      navigate('/dashboard');
    } catch {
      setError('Authentication failed. Please verify clinician credentials.');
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
          <div className="flex items-center justify-between pb-3 mb-4 border-b border-clinical-border">
            <h2 className="text-clinical-text font-semibold text-sm flex items-center gap-2">
              <KeyRound className="w-4 h-4 text-clinical-muted" />
              Clinician Authentication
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
                  type={showPwd ? 'text' : 'password'}
                  className="input pr-10"
                  placeholder="••••••••••••"
                  value={password}
                  onChange={e => setPassword(e.target.value)}
                  autoComplete="current-password"
                  required
                />
                <button
                  type="button"
                  onClick={() => setShowPwd(v => !v)}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-clinical-muted hover:text-clinical-text p-1"
                >
                  {showPwd ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                </button>
              </div>
            </div>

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
              ) : (
                'Access Clinical Dashboard'
              )}
            </button>
          </form>

          {/* Evaluation Demo Credentials Helper */}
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
        </div>

        {/* Security / Research Footer */}
        <div className="text-center space-y-1">
          <div className="flex items-center justify-center gap-1.5 text-clinical-muted text-xs">
            <Shield className="w-3.5 h-3.5" />
            End-to-End Cryptographic Ingestion &amp; Device Identity
          </div>
          <p className="text-[11px] text-clinical-muted">
            University Research Prototype · Rural Telehealth Network (2G GPRS + SMS)
          </p>
        </div>
      </div>
    </div>
  );
}
