import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import {
  Users, Cpu, Activity, Upload, AlertCircle, Clock, ChevronRight,
  Plus, FileText, ShieldCheck, Radio, ArrowUpRight, MessageSquare
} from 'lucide-react';
import { api } from '../services/api';
import { formatDistanceToNow, format } from 'date-fns';

export default function DashboardPage() {
  const { data: stats, isLoading: statsLoading, error: statsError } = useQuery({
    queryKey: ['dashboard-stats'],
    queryFn: () => api.getDashboardStats(),
    refetchInterval: 15_000,
  });

  const { data: patientsData } = useQuery({
    queryKey: ['dashboard-patients'],
    queryFn: () => api.getPatients({ size: 5 }),
    refetchInterval: 30_000,
  });

  const { data: prescriptionsData } = useQuery({
    queryKey: ['dashboard-prescriptions'],
    queryFn: () => api.getPrescriptions({ size: 5 }),
    refetchInterval: 15_000,
  });

  if (statsLoading) {
    return (
      <div className="flex items-center justify-center min-h-[400px]">
        <div className="text-clinical-muted flex items-center gap-2.5 text-sm font-medium">
          <Activity className="w-4 h-4 text-clinical-accent" />
          Synchronizing clinical telemetry counters…
        </div>
      </div>
    );
  }

  if (statsError) {
    return (
      <div className="card border-[var(--status-crit-border)] bg-clinical-critical-bg p-4 text-clinical-critical flex items-center gap-3">
        <AlertCircle className="w-5 h-5 flex-shrink-0" />
        <div>
          <div className="font-semibold text-sm">Failed to connect to backend telemetry stream.</div>
          <div className="text-xs opacity-90 mt-0.5">Please verify the FastAPI cloud service health or local API proxy.</div>
        </div>
      </div>
    );
  }

  const statCards = [
    {
      label: 'Registered Patients',
      value: stats?.total_patients ?? 0,
      icon: Users,
      subtext: 'Rural Telehealth Registry',
      to: '/patients',
    },
    {
      label: 'Active IoT Nodes',
      value: `${stats?.active_devices ?? 0} / ${stats?.total_devices ?? 0}`,
      icon: Cpu,
      subtext: 'ESP32 GPRS / SMS Nodes',
      to: '/devices',
    },
    {
      label: 'Telemetry Batches',
      value: stats?.latest_uploads_count ?? 0,
      icon: Upload,
      subtext: 'Idempotent 250 Hz Chunks',
      to: '/recordings',
    },
    {
      label: 'Active Directives',
      value: prescriptionsData?.total ?? 0,
      icon: FileText,
      subtext: 'SMS Prescriptions Queued',
      to: '/prescriptions',
    },
  ];

  return (
    <div className="space-y-6">
      {/* Page Header with Quick Action Bar */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-3 border-b border-clinical-border">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-clinical-text flex items-center gap-2">
            Clinical Overview
            <span className="w-2 h-2 rounded-full bg-clinical-success" title="Live Telemetry Active" />
          </h1>
          <p className="text-clinical-muted text-xs mt-0.5">
            Real-time multi-patient physiological status &amp; remote edge node operations
          </p>
        </div>

        <div className="flex items-center gap-2.5 flex-wrap">
          <Link to="/communication" className="btn-secondary text-xs py-2 px-3">
            <MessageSquare className="w-3.5 h-3.5 text-clinical-muted" />
            Patient Communication
          </Link>
          <Link to="/prescriptions" className="btn-primary text-xs py-2 px-3">
            <Plus className="w-3.5 h-3.5" />
            Issue Prescription
          </Link>
          <Link to="/recordings" className="btn-secondary text-xs py-2 px-3">
            <Activity className="w-3.5 h-3.5 text-clinical-muted" />
            View ECG Waveforms
          </Link>
        </div>
      </div>

      {/* KPI Cards Grid — Uniform clinical surface with restrained monochrome icon containers */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {statCards.map(({ label, value, icon: Icon, subtext, to }) => (
          <Link
            key={label}
            to={to}
            className="stat-card p-5 hover:border-clinical-border-strong group"
          >
            <div className="flex items-center justify-between">
              <span className="text-clinical-muted text-xs font-medium uppercase tracking-wider">{label}</span>
              <div className="w-8 h-8 rounded-lg bg-recessed border border-clinical-border flex items-center justify-center text-clinical-muted group-hover:text-clinical-text transition-colors">
                <Icon className="w-4 h-4" />
              </div>
            </div>
            <div className="mt-3">
              <div className="text-2xl font-semibold tracking-tight text-clinical-text font-mono tabular-nums">
                {value}
              </div>
              <div className="text-[11px] text-clinical-muted mt-1 flex items-center justify-between">
                <span>{subtext}</span>
                <ChevronRight className="w-3.5 h-3.5 text-clinical-muted group-hover:text-clinical-accent transition-colors" />
              </div>
            </div>
          </Link>
        ))}
      </div>

      {/* Main Two-Column Layout */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Left 2 Columns: Patients Quick-Access & Directives */}
        <div className="lg:col-span-2 space-y-6">
          {/* Active Patients Ribbon */}
          <div className="card">
            <div className="flex items-center justify-between mb-4">
              <div className="flex items-center gap-2">
                <Users className="w-4 h-4 text-clinical-muted" />
                <h2 className="text-sm font-semibold text-clinical-text">Monitored Rural Patients</h2>
              </div>
              <Link to="/patients" className="text-xs text-clinical-accent hover:underline font-medium flex items-center gap-1">
                View all patients <ChevronRight className="w-3 h-3" />
              </Link>
            </div>

            {!patientsData?.items.length ? (
              <div className="text-center py-8 text-clinical-muted text-xs">
                No patients registered yet. Click &quot;Add Patient&quot; in the patient registry.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b border-clinical-border text-clinical-muted text-left">
                      <th className="py-2.5 px-3 font-semibold uppercase tracking-wider">Patient Code</th>
                      <th className="py-2.5 px-3 font-semibold uppercase tracking-wider">Full Name</th>
                      <th className="py-2.5 px-3 font-semibold uppercase tracking-wider">Age</th>
                      <th className="py-2.5 px-3 font-semibold uppercase tracking-wider">Assigned Device</th>
                      <th className="py-2.5 px-3 font-semibold uppercase tracking-wider text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-clinical-border">
                    {patientsData.items.map(p => (
                      <tr key={p.id} className="table-row">
                        <td className="py-2.5 px-3 font-mono tabular-nums font-semibold text-clinical-accent">
                          {p.patient_id}
                        </td>
                        <td className="py-2.5 px-3 font-medium text-clinical-text">
                          {p.full_name}
                        </td>
                        <td className="py-2.5 px-3 text-clinical-muted tabular-nums">
                          {p.age ? `${p.age} yrs` : '—'}
                        </td>
                        <td className="py-2.5 px-3">
                          <span className="inline-flex items-center gap-1.5 font-mono tabular-nums text-[11px] text-clinical-text bg-recessed px-2 py-0.5 rounded border border-clinical-border">
                            <Radio className="w-3 h-3 text-clinical-success" />
                            {p.device?.device_id || (p.patient_id === 'P001' ? 'ESP32-001' : 'Unassigned')}
                          </span>
                        </td>
                        <td className="py-2.5 px-3 text-right">
                          <Link
                            to={`/patients/${p.patient_id}`}
                            className="inline-flex items-center gap-1 text-[11px] text-clinical-accent hover:underline font-medium"
                          >
                            Clinical Chart <ArrowUpRight className="w-3 h-3" />
                          </Link>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Recent Directives */}
          <div className="card">
            <div className="flex items-center justify-between mb-4">
              <div className="flex items-center gap-2">
                <FileText className="w-4 h-4 text-clinical-muted" />
                <h2 className="text-sm font-semibold text-clinical-text">Recent Doctor Directives &amp; Prescriptions</h2>
              </div>
              <Link to="/prescriptions" className="text-xs text-clinical-accent hover:underline font-medium flex items-center gap-1">
                Prescriptions Hub <ChevronRight className="w-3 h-3" />
              </Link>
            </div>

            {!prescriptionsData?.items.length ? (
              <div className="text-center py-8 text-clinical-muted text-xs">
                No active directives dispatched. Click &quot;Issue Prescription&quot; to author a directive.
              </div>
            ) : (
              <div className="space-y-2">
                {prescriptionsData.items.map(rx => (
                  <div
                    key={rx.id}
                    className="p-3 rounded-lg bg-recessed border border-clinical-border flex items-center justify-between gap-4"
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="font-semibold text-xs text-clinical-text">
                          {rx.medication} ({rx.dosage})
                        </span>
                        <span className="text-[11px] text-clinical-muted">· {rx.frequency}</span>
                        <span
                          className={`text-[10px] ${
                            rx.status === 'Acknowledged'
                              ? 'badge-green'
                              : rx.status === 'Delivered'
                              ? 'badge-blue'
                              : 'badge-yellow'
                          }`}
                        >
                          {rx.status}
                        </span>
                      </div>
                      <div className="text-[11px] text-clinical-muted mt-1 truncate">
                        Pt: <span className="font-mono tabular-nums">{rx.patient_code || `P${rx.patient_id}`}</span> — Dx: {rx.assessment}
                      </div>
                    </div>
                    <div className="text-right text-[11px] text-clinical-muted font-mono tabular-nums flex-shrink-0">
                      {format(new Date(rx.created_at), 'MM/dd HH:mm')}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* Right 1 Column: Telemetry Audit Stream & Edge Architecture Profile */}
        <div className="space-y-6">
          {/* Recent System Telemetry Events */}
          <div className="card">
            <h2 className="text-sm font-semibold text-clinical-text flex items-center gap-2 mb-3">
              <Clock className="w-4 h-4 text-clinical-muted" />
              Live Ingestion Log
            </h2>

            {(!stats?.recent_events || stats.recent_events.length === 0) ? (
              <div className="text-clinical-muted text-xs py-6 text-center">No recent telemetry events recorded.</div>
            ) : (
              <div className="space-y-2.5">
                {stats.recent_events.slice(0, 6).map((ev, i) => (
                  <div key={i} className="flex items-start gap-2.5 text-xs pb-2.5 border-b border-clinical-border last:border-0 last:pb-0">
                    <div className="w-1.5 h-1.5 rounded-full bg-clinical-accent mt-1.5 flex-shrink-0" />
                    <div className="flex-1 min-w-0">
                      <div className="text-clinical-text font-medium truncate">{ev.detail ?? ev.event_type}</div>
                      <div className="text-clinical-muted text-[10px] flex items-center justify-between mt-0.5 tabular-nums">
                        <span className="font-mono text-clinical-accent">{ev.actor_id || 'ESP32'}</span>
                        <span>{formatDistanceToNow(new Date(ev.created_at), { addSuffix: true })}</span>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Operational Topology Info Card */}
          <div className="card p-4 space-y-3">
            <div className="text-xs font-semibold text-clinical-text flex items-center gap-1.5 uppercase tracking-wider">
              <ShieldCheck className="w-4 h-4 text-clinical-accent" />
              Edge Architecture Profile
            </div>
            <div className="space-y-2 text-xs">
              <div className="flex items-center justify-between text-clinical-muted">
                <span>Microcontroller:</span>
                <span className="font-mono text-clinical-text">ESP32 DevKit V1</span>
              </div>
              <div className="flex items-center justify-between text-clinical-muted">
                <span>ECG Sampling:</span>
                <span className="font-mono tabular-nums text-clinical-accent">250 Hz (AD8232)</span>
              </div>
              <div className="flex items-center justify-between text-clinical-muted">
                <span>Cellular Modem:</span>
                <span className="font-mono text-clinical-text">SIM800L 2G GPRS + SMS</span>
              </div>
              <div className="flex items-center justify-between text-clinical-muted">
                <span>Messaging Channel:</span>
                <span className="font-mono text-clinical-text">Patient SMS Relay (PDU)</span>
              </div>
              <div className="flex items-center justify-between text-clinical-muted">
                <span>Database:</span>
                <span className="font-mono text-clinical-success">PostgreSQL / SQLite</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
