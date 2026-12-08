import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import {
  Activity, Heart, Droplets, Thermometer, FileText, MessageSquare,
  LogOut, Sun, Moon, RefreshCw, Clock, User, ArrowDownLeft, ArrowUpRight,
  AlertTriangle, CheckCircle
} from 'lucide-react';
import { api } from '../services/api';
import { useAuth } from '../hooks/useAuth';
import { useTheme } from '../hooks/useTheme';
import ECGSessionStrip from '../components/ECGSessionStrip';
import { formatLocalDateTime } from '../utils/dateTime';

type PortalTab = 'overview' | 'vitals' | 'prescriptions' | 'messages';

export default function PatientPortalPage() {
  const { patientUser, logout } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const navigate = useNavigate();
  const [activeTab, setActiveTab] = useState<PortalTab>('overview');

  const patientCode = patientUser?.patient_id ?? '';

  const { data: profile, refetch: refetchProfile, isFetching: profileFetching } = useQuery({
    queryKey: ['portal-profile', patientCode],
    queryFn: () => api.getPatient(patientCode),
    enabled: !!patientCode,
    refetchInterval: 15_000,
  });

  const { data: vitals = [], refetch: refetchVitals } = useQuery({
    queryKey: ['portal-vitals', patientCode],
    queryFn: () => api.getPatientVitals(patientCode, 100),
    enabled: !!patientCode,
    refetchInterval: 15_000,
  });

  const { data: ecgSessions = [], refetch: refetchEcg } = useQuery({
    queryKey: ['portal-ecg', patientCode],
    queryFn: () => api.getPatientECGRecordings(patientCode),
    enabled: !!patientCode,
    refetchInterval: 15_000,
  });

  const { data: prescriptions = [], refetch: refetchRx } = useQuery({
    queryKey: ['portal-prescriptions', patientCode],
    queryFn: () => api.getPatientPrescriptions(patientCode),
    enabled: !!patientCode,
    refetchInterval: 30_000,
  });

  const { data: messagesData, refetch: refetchMsgs } = useQuery({
    queryKey: ['portal-messages', patientCode],
    queryFn: () => api.getPatientMessages(patientCode, { order: 'desc', size: 100 }),
    enabled: !!patientCode,
    refetchInterval: 20_000,
  });

  const handleRefreshAll = () => {
    refetchProfile();
    refetchVitals();
    refetchEcg();
    refetchRx();
    refetchMsgs();
  };

  const handleLogout = () => {
    logout();
    navigate('/login', { replace: true });
  };

  const p = profile || patientUser;
  const latestHR = vitals.find(v => v.heart_rate_bpm !== null);
  const latestSpO2 = vitals.find(v => v.spo2_percent !== null && v.spo2_percent > 0);
  const latestTemp = vitals.find(v => v.temperature_c !== null && v.temperature_c > -50);
  const latestECG = ecgSessions[0];
  const messages = messagesData?.items ?? [];

  return (
    <div className="min-h-screen bg-canvas text-clinical-text font-sans">
      {/* Standalone Patient Header (no admin sidebar) */}
      <header className="sticky top-0 z-30 bg-surface border-b border-clinical-border">
        <div className="max-w-6xl mx-auto px-4 sm:px-6 h-16 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-9 h-9 rounded-lg bg-recessed border border-clinical-border flex items-center justify-center flex-shrink-0">
              <Activity className="w-5 h-5 text-clinical-accent" />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <span className="font-semibold text-sm text-clinical-text truncate">
                  {p?.full_name || 'Patient Portal'}
                </span>
                <span className="font-mono tabular-nums text-[11px] px-2 py-0.5 rounded bg-recessed border border-clinical-border text-clinical-accent font-medium">
                  {patientCode}
                </span>
              </div>
              <div className="text-[11px] text-clinical-muted truncate">
                Personal Health &amp; Telemetry Portal
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2 flex-shrink-0">
            <button
              type="button"
              onClick={handleRefreshAll}
              disabled={profileFetching}
              className="btn-secondary text-xs py-1.5 px-2.5"
              title="Refresh readings"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${profileFetching ? 'animate-spin' : ''}`} />
              <span className="hidden sm:inline">Refresh</span>
            </button>

            <button
              type="button"
              onClick={toggleTheme}
              className="p-2 rounded-lg bg-recessed hover:bg-surface border border-clinical-border text-clinical-muted hover:text-clinical-text transition-colors"
              title={`Switch to ${theme === 'dark' ? 'Light' : 'Dark'} Mode`}
              aria-label="Toggle theme"
            >
              {theme === 'dark' ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
            </button>

            <button
              type="button"
              onClick={handleLogout}
              className="btn-secondary text-xs py-1.5 px-3 text-clinical-critical border-[var(--status-crit-border)] hover:bg-clinical-critical-bg"
            >
              <LogOut className="w-3.5 h-3.5" />
              <span>Sign Out</span>
            </button>
          </div>
        </div>
      </header>

      <main className="max-w-6xl mx-auto px-4 sm:px-6 py-6 space-y-6">
        {/* Top Latest Vitals Cards */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {/* Heart Rate */}
          <div className="stat-card p-5">
            <div className="flex items-center justify-between">
              <span className="text-clinical-muted text-xs font-semibold uppercase tracking-wider">Heart Rate</span>
              <div className="w-7 h-7 rounded-lg bg-recessed border border-clinical-border flex items-center justify-center text-clinical-muted">
                <Heart className="w-4 h-4" />
              </div>
            </div>
            <div className="mt-3 flex items-baseline gap-1.5">
              <span className="text-3xl font-semibold font-mono tabular-nums text-clinical-text">
                {latestHR?.heart_rate_bpm != null ? latestHR.heart_rate_bpm.toFixed(0) : '—'}
              </span>
              <span className="text-xs font-mono text-clinical-muted">BPM</span>
            </div>
            <div className="mt-2 text-[11px] text-clinical-muted font-mono tabular-nums flex items-center gap-1">
              <Clock className="w-3 h-3 flex-shrink-0" />
              {latestHR ? formatLocalDateTime(latestHR.recorded_at || latestHR.created_at) : 'No reading yet'}
            </div>
          </div>

          {/* SpO2 */}
          <div className="stat-card p-5">
            <div className="flex items-center justify-between">
              <span className="text-clinical-muted text-xs font-semibold uppercase tracking-wider">SpO₂</span>
              <div className="w-7 h-7 rounded-lg bg-recessed border border-clinical-border flex items-center justify-center text-clinical-muted">
                <Droplets className="w-4 h-4" />
              </div>
            </div>
            <div className="mt-3 flex items-baseline gap-1.5">
              <span className="text-3xl font-semibold font-mono tabular-nums text-clinical-text">
                {latestSpO2?.spo2_percent != null ? latestSpO2.spo2_percent.toFixed(1) : '—'}
              </span>
              <span className="text-xs font-mono text-clinical-muted">%</span>
            </div>
            <div className="mt-2 text-[11px] text-clinical-muted font-mono tabular-nums flex items-center gap-1">
              <Clock className="w-3 h-3 flex-shrink-0" />
              {latestSpO2 ? formatLocalDateTime(latestSpO2.recorded_at || latestSpO2.created_at) : 'No reading yet'}
            </div>
          </div>

          {/* Temperature */}
          <div className="stat-card p-5">
            <div className="flex items-center justify-between">
              <span className="text-clinical-muted text-xs font-semibold uppercase tracking-wider">Temperature</span>
              <div className="w-7 h-7 rounded-lg bg-recessed border border-clinical-border flex items-center justify-center text-clinical-muted">
                <Thermometer className="w-4 h-4" />
              </div>
            </div>
            <div className="mt-3 flex items-baseline gap-1.5">
              <span className="text-3xl font-semibold font-mono tabular-nums text-clinical-text">
                {latestTemp?.temperature_c != null ? latestTemp.temperature_c.toFixed(2) : '—'}
              </span>
              <span className="text-xs font-mono text-clinical-muted">°C</span>
            </div>
            <div className="mt-2 text-[11px] text-clinical-muted font-mono tabular-nums flex items-center gap-1">
              <Clock className="w-3 h-3 flex-shrink-0" />
              {latestTemp ? formatLocalDateTime(latestTemp.recorded_at || latestTemp.created_at) : 'No reading yet'}
            </div>
          </div>

          {/* Latest ECG Session Status */}
          <div className="stat-card p-5">
            <div className="flex items-center justify-between">
              <span className="text-clinical-muted text-xs font-semibold uppercase tracking-wider">Latest ECG</span>
              <div className="w-7 h-7 rounded-lg bg-recessed border border-clinical-border flex items-center justify-center text-clinical-muted">
                <Activity className="w-4 h-4" />
              </div>
            </div>
            <div className="mt-3 flex items-center gap-2">
              {latestECG ? (
                <span
                  className={
                    latestECG.lead_off
                      ? 'badge-yellow'
                      : latestECG.status === 'Completed'
                      ? 'badge-green'
                      : 'badge-blue'
                  }
                >
                  {latestECG.lead_off ? (
                    <>
                      <AlertTriangle className="w-3.5 h-3.5" />
                      Lead-Off ({latestECG.status})
                    </>
                  ) : (
                    <>
                      <CheckCircle className="w-3.5 h-3.5" />
                      {latestECG.status}
                    </>
                  )}
                </span>
              ) : (
                <span className="text-sm font-medium text-clinical-muted">No sessions</span>
              )}
            </div>
            <div className="mt-2 text-[11px] text-clinical-muted font-mono tabular-nums flex items-center gap-1">
              <Clock className="w-3 h-3 flex-shrink-0" />
              {latestECG ? formatLocalDateTime(latestECG.recorded_at || latestECG.created_at) : 'Waiting for ECG'}
            </div>
          </div>
        </div>

        {/* Navigation Tabs */}
        <div className="flex items-center gap-2 border-b border-clinical-border overflow-x-auto">
          {(
            [
              { id: 'overview', label: 'ECG & Overview', icon: Activity },
              { id: 'vitals', label: `Vitals History (${vitals.length})`, icon: Heart },
              { id: 'prescriptions', label: `Prescriptions (${prescriptions.length})`, icon: FileText },
              { id: 'messages', label: `Doctor Messages (${messages.length})`, icon: MessageSquare },
            ] as const
          ).map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              onClick={() => setActiveTab(id)}
              className={`flex items-center gap-2 px-4 py-2.5 text-xs font-semibold border-b-2 transition-colors whitespace-nowrap ${
                activeTab === id
                  ? 'border-clinical-accent text-clinical-accent'
                  : 'border-transparent text-clinical-muted hover:text-clinical-text'
              }`}
            >
              <Icon className="w-3.5 h-3.5" />
              {label}
            </button>
          ))}
        </div>

        {/* Tab Views */}
        {activeTab === 'overview' && (
          <div className="space-y-6">
            <ECGSessionStrip sessions={ecgSessions} title="My ECG Waveform Sessions" compactHeight={340} />

            {/* Patient Summary Footer Card */}
            <div className="card grid grid-cols-1 sm:grid-cols-3 gap-4 text-xs">
              <div>
                <div className="text-clinical-muted uppercase tracking-wider text-[11px] font-semibold">Profile</div>
                <div className="mt-1 font-medium text-clinical-text flex items-center gap-1.5">
                  <User className="w-3.5 h-3.5 text-clinical-muted" />
                  {p?.full_name} {p?.age ? `(${p.age} yrs)` : ''}
                </div>
              </div>
              <div>
                <div className="text-clinical-muted uppercase tracking-wider text-[11px] font-semibold">Registered Phone</div>
                <div className="mt-1 font-mono tabular-nums text-clinical-text">
                  {p?.phone_number || 'Not registered'}
                </div>
              </div>
              <div>
                <div className="text-clinical-muted uppercase tracking-wider text-[11px] font-semibold">Assigned Monitor</div>
                <div className="mt-1 font-mono tabular-nums text-clinical-text">
                  {p?.device?.device_id || 'Unassigned'}
                </div>
              </div>
            </div>
          </div>
        )}

        {activeTab === 'vitals' && (
          <div className="card p-0 overflow-hidden">
            <div className="p-4 border-b border-clinical-border bg-recessed flex items-center justify-between">
              <span className="text-sm font-semibold text-clinical-text">Recorded Vitals Log</span>
              <span className="text-xs font-mono tabular-nums text-clinical-muted">
                Local Time · {vitals.length} entries
              </span>
            </div>
            {!vitals.length ? (
              <div className="text-center py-12 text-xs text-clinical-muted">No vital readings recorded yet.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-clinical-border bg-recessed text-clinical-muted">
                      <th className="px-5 py-3 font-semibold uppercase tracking-wider">Date &amp; Time (Local)</th>
                      <th className="px-5 py-3 font-semibold uppercase tracking-wider">Heart Rate</th>
                      <th className="px-5 py-3 font-semibold uppercase tracking-wider">SpO₂</th>
                      <th className="px-5 py-3 font-semibold uppercase tracking-wider">Temperature</th>
                      <th className="px-5 py-3 font-semibold uppercase tracking-wider">Source</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-clinical-border">
                    {vitals.map(v => (
                      <tr key={v.id} className="table-row">
                        <td className="px-5 py-3 font-mono tabular-nums text-clinical-text">
                          {formatLocalDateTime(v.recorded_at || v.created_at)}
                        </td>
                        <td className="px-5 py-3 font-mono tabular-nums font-medium text-clinical-text">
                          {v.heart_rate_bpm != null ? `${v.heart_rate_bpm.toFixed(0)} BPM` : '—'}
                        </td>
                        <td className="px-5 py-3 font-mono tabular-nums font-medium text-clinical-text">
                          {v.spo2_percent != null ? `${v.spo2_percent.toFixed(1)}%` : '—'}
                        </td>
                        <td className="px-5 py-3 font-mono tabular-nums font-medium text-clinical-text">
                          {v.temperature_c != null ? `${v.temperature_c.toFixed(2)} °C` : '—'}
                        </td>
                        <td className="px-5 py-3">
                          <span className={v.is_simulated ? 'badge-gray' : 'badge-green'}>
                            {v.is_simulated ? 'Simulated' : 'Sensor'}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}

        {activeTab === 'prescriptions' && (
          <div className="space-y-3">
            {!prescriptions.length ? (
              <div className="card text-center py-12 text-xs text-clinical-muted">
                No prescriptions have been issued for you yet.
              </div>
            ) : (
              prescriptions.map(rx => (
                <div key={rx.id} className="card space-y-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-clinical-border">
                    <div>
                      <div className="text-sm font-semibold text-clinical-text">{rx.medication}</div>
                      <div className="text-xs text-clinical-muted">Assessment: {rx.assessment}</div>
                    </div>
                    <div className="flex items-center gap-2">
                      <span className={rx.status === 'Acknowledged' || rx.status === 'Delivered' ? 'badge-green' : 'badge-yellow'}>
                        {rx.status}
                      </span>
                      <span className="text-[11px] font-mono tabular-nums text-clinical-muted">
                        {formatLocalDateTime(rx.created_at)}
                      </span>
                    </div>
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 text-xs">
                    <div>
                      <span className="text-clinical-muted">Dosage: </span>
                      <span className="font-medium text-clinical-text">{rx.dosage}</span>
                    </div>
                    <div>
                      <span className="text-clinical-muted">Frequency: </span>
                      <span className="font-medium text-clinical-text">{rx.frequency}</span>
                    </div>
                    <div>
                      <span className="text-clinical-muted">Duration: </span>
                      <span className="font-medium text-clinical-text">{rx.duration}</span>
                    </div>
                  </div>
                  {rx.instructions && (
                    <div className="text-xs text-clinical-text bg-recessed border border-clinical-border rounded-lg p-2.5">
                      {rx.instructions}
                    </div>
                  )}
                  <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-clinical-muted">
                    <span>Prescribed by {rx.doctor_name || 'Attending Clinician'}</span>
                    {rx.follow_up_date && <span>Follow-up: {rx.follow_up_date}</span>}
                  </div>
                </div>
              ))
            )}
          </div>
        )}

        {activeTab === 'messages' && (
          <div className="space-y-3">
            {!messages.length ? (
              <div className="card text-center py-12 text-xs text-clinical-muted">
                No SMS or clinical messages exchanged yet.
              </div>
            ) : (
              messages.map(m => {
                const isIncoming = m.direction === 'INCOMING';
                return (
                  <div key={m.id} className="card space-y-1.5">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                      <span className="inline-flex items-center gap-1.5 font-semibold text-clinical-text">
                        {isIncoming ? (
                          <ArrowDownLeft className="w-3.5 h-3.5 text-clinical-accent" />
                        ) : (
                          <ArrowUpRight className="w-3.5 h-3.5 text-clinical-success" />
                        )}
                        {isIncoming ? 'Patient Reply (SMS)' : `From ${m.doctor_name || 'Clinician'}`}
                      </span>
                      <div className="flex items-center gap-2">
                        <span className="badge-gray text-[10px]">{m.status}</span>
                        <span className="text-[11px] font-mono tabular-nums text-clinical-muted">
                          {formatLocalDateTime(m.received_at || m.created_at)}
                        </span>
                      </div>
                    </div>
                    <p className="text-xs text-clinical-text whitespace-pre-wrap">{m.body}</p>
                  </div>
                );
              })
            )}
          </div>
        )}
      </main>
    </div>
  );
}
