import { useQuery } from '@tanstack/react-query';
import {
  Server, Database, Shield, Radio, RefreshCw, Cpu, Activity
} from 'lucide-react';
import { api } from '../services/api';
import { format } from 'date-fns';

export default function SystemStatusPage({ embedded = false }: { embedded?: boolean }) {
  const { data: health, refetch: refetchHealth, isFetching } = useQuery({
    queryKey: ['system-health'],
    queryFn: api.getHealth,
    refetchInterval: 15000,
  });

  const { data: stats, isLoading: statsLoading } = useQuery({
    queryKey: ['dashboard-stats-system'],
    queryFn: api.getDashboardStats,
    refetchInterval: 15000,
  });

  const { data: settings } = useQuery({
    queryKey: ['system-settings'],
    queryFn: api.getSettings,
  });

  const isHealthy = health?.status === 'ok' || health?.status === 'healthy';
  const dbLabel =
    health?.database === 'postgresql'
      ? 'PostgreSQL (Neon)'
      : health?.database === 'sqlite'
      ? 'SQLite'
      : health?.database === 'connected'
      ? 'Connected'
      : 'Unavailable';

  return (
    <div className="space-y-6 max-w-7xl">
      {/* Header */}
      {!embedded ? (
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 pb-3 border-b border-clinical-border">
          <div>
            <h1 className="text-xl font-bold text-clinical-text flex items-center gap-2">
              <Server className="w-5 h-5 text-clinical-muted" />
              System Status &amp; Diagnostics
            </h1>
            <p className="text-clinical-muted text-xs mt-0.5">
              Server environment metrics, database storage telemetry, and security audit log
            </p>
          </div>

          <button
            onClick={() => refetchHealth()}
            disabled={isFetching}
            className="btn-secondary text-xs flex items-center gap-2 self-start sm:self-auto"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${isFetching ? 'animate-spin text-clinical-accent' : ''}`} />
            Run Health Probe
          </button>
        </div>
      ) : (
        <div className="flex justify-end">
          <button
            onClick={() => refetchHealth()}
            disabled={isFetching}
            className="btn-secondary text-xs flex items-center gap-2"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${isFetching ? 'animate-spin text-clinical-accent' : ''}`} />
            Run Health Probe
          </button>
        </div>
      )}

      {/* Health Check Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="card p-4">
          <div className="flex items-center justify-between text-clinical-muted text-xs font-semibold uppercase">
            <span>FastAPI Server</span>
            <Server className="w-4 h-4" />
          </div>
          <div className="mt-2.5 flex items-center gap-2">
            <span className={`w-2 h-2 rounded-full ${isHealthy ? 'bg-clinical-success' : 'bg-clinical-critical'}`} />
            <span className="text-lg font-semibold text-clinical-text">
              {isHealthy ? 'Operational' : 'Degraded'}
            </span>
          </div>
          <div className="text-xs text-clinical-muted mt-1">Uvicorn ASGI Backend</div>
        </div>

        <div className="card p-4">
          <div className="flex items-center justify-between text-clinical-muted text-xs font-semibold uppercase">
            <span>Database Storage</span>
            <Database className="w-4 h-4" />
          </div>
          <div className="mt-2.5 flex items-center gap-2">
            <span className={`w-2 h-2 rounded-full ${health?.database ? 'bg-clinical-success' : 'bg-clinical-critical'}`} />
            <span className="text-lg font-semibold text-clinical-text">
              {dbLabel}
            </span>
          </div>
          <div className="text-xs text-clinical-muted mt-1">SQLAlchemy Async Engine</div>
        </div>

        <div className="card p-4">
          <div className="flex items-center justify-between text-clinical-muted text-xs font-semibold uppercase">
            <span>SIM800L GPRS Gateway</span>
            <Radio className="w-4 h-4" />
          </div>
          <div className="mt-2.5 flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-clinical-accent" />
            <span className="text-lg font-semibold text-clinical-text">HTTP Relay</span>
          </div>
          <div className="text-xs text-clinical-muted mt-1">2G Rural Cellular Interface</div>
        </div>

        <div className="card p-4">
          <div className="flex items-center justify-between text-clinical-muted text-xs font-semibold uppercase">
            <span>Device Security</span>
            <Shield className="w-4 h-4" />
          </div>
          <div className="mt-2.5 flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-clinical-success" />
            <span className="text-lg font-semibold text-clinical-text">O(1) Prefixed Keys</span>
          </div>
          <div className="text-xs text-clinical-muted mt-1">Bcrypt Hash Verification</div>
        </div>
      </div>

      {/* Database Entity Row Counts */}
      <div className="card p-5">
        <h2 className="section-title text-sm flex items-center gap-2">
          <Database className="w-4 h-4 text-clinical-muted" />
          Database Row Counts &amp; Volume
        </h2>
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 mt-3">
          <div className="bg-recessed p-3 rounded-lg border border-clinical-border">
            <span className="text-xs text-clinical-muted">Total Registered Patients</span>
            <div className="text-xl font-semibold font-mono tabular-nums text-clinical-accent mt-1">{stats?.total_patients ?? 0}</div>
          </div>
          <div className="bg-recessed p-3 rounded-lg border border-clinical-border">
            <span className="text-xs text-clinical-muted">Active Devices Reporting</span>
            <div className="text-xl font-semibold font-mono tabular-nums text-clinical-text mt-1">{stats?.active_devices ?? 0} / {stats?.total_devices ?? 0}</div>
          </div>
          <div className="bg-recessed p-3 rounded-lg border border-clinical-border">
            <span className="text-xs text-clinical-muted">ECG Recording Sessions</span>
            <div className="text-xl font-semibold font-mono tabular-nums text-clinical-text mt-1">{stats?.recent_ecg_count ?? 0}</div>
          </div>
          <div className="bg-recessed p-3 rounded-lg border border-clinical-border">
            <span className="text-xs text-clinical-muted">Telemetry Ingest Batches</span>
            <div className="text-xl font-semibold font-mono tabular-nums text-clinical-text mt-1">{stats?.latest_uploads_count ?? 0}</div>
          </div>
        </div>
      </div>

      {/* Security Audit Events Log */}
      <div className="card p-0 overflow-hidden">
        <div className="p-4 border-b border-clinical-border bg-recessed flex items-center justify-between">
          <h2 className="text-sm font-semibold text-clinical-text flex items-center gap-2">
            <Activity className="w-4 h-4 text-clinical-muted" />
            Live Security &amp; Telemetry Audit Trail
          </h2>
          <span className="text-xs text-clinical-muted font-mono">Immutable audit_events table</span>
        </div>

        {statsLoading ? (
          <div className="text-clinical-muted text-xs text-center py-16 flex items-center justify-center gap-2">
            <Activity className="w-4 h-4 text-clinical-accent" />
            Loading audit log…
          </div>
        ) : !stats?.recent_events?.length ? (
          <div className="text-center py-16 text-clinical-muted text-sm">No audit events recorded yet.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left">
              <thead>
                <tr className="border-b border-clinical-border text-xs font-semibold text-clinical-muted uppercase bg-recessed">
                  <th className="px-5 py-3">Timestamp (UTC)</th>
                  <th className="px-5 py-3">Event Type</th>
                  <th className="px-5 py-3">Actor</th>
                  <th className="px-5 py-3">Audit Details</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-clinical-border text-xs">
                {stats.recent_events.map((ev, i) => (
                  <tr key={i} className="table-row">
                    <td className="px-5 py-3 font-mono tabular-nums text-clinical-muted">
                      {format(new Date(ev.created_at), 'yyyy-MM-dd HH:mm:ss')}
                    </td>
                    <td className="px-5 py-3">
                      <span
                        className={`text-[11px] font-mono ${
                          ev.event_type.includes('error') || ev.event_type.includes('failed')
                            ? 'badge-red'
                            : ev.event_type.includes('login') || ev.event_type.includes('auth')
                            ? 'badge-blue'
                            : 'badge-gray'
                        }`}
                      >
                        {ev.event_type}
                      </span>
                    </td>
                    <td className="px-5 py-3 font-mono text-clinical-text">
                      {ev.actor_type}: {ev.actor_id ?? 'system'}
                    </td>
                    <td className="px-5 py-3 text-clinical-text">
                      {ev.detail ?? '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Environment Diagnostics */}
      <div className="card p-5">
        <h2 className="section-title text-sm flex items-center gap-2">
          <Cpu className="w-4 h-4 text-clinical-muted" />
          Environment &amp; Server Configuration
        </h2>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3 mt-3 text-xs text-clinical-muted">
          <div className="flex justify-between py-1.5 border-b border-clinical-border">
            <span>Application Version:</span>
            <span className="font-mono tabular-nums text-clinical-text">{settings?.app_version ?? '1.0.0'}</span>
          </div>
          <div className="flex justify-between py-1.5 border-b border-clinical-border">
            <span>Max ECG Samples Per Ingest Batch:</span>
            <span className="font-mono tabular-nums text-clinical-text">{settings?.max_ecg_samples_per_batch ?? 10000} samples</span>
          </div>
          <div className="flex justify-between py-1.5 border-b border-clinical-border">
            <span>Stale Telemetry Threshold:</span>
            <span className="font-mono tabular-nums text-clinical-text">{settings?.stale_reading_threshold_minutes ?? 15} minutes</span>
          </div>
          <div className="flex justify-between py-1.5 border-b border-clinical-border">
            <span>Database Driver:</span>
            <span className="font-mono text-clinical-text">Async SQLAlchemy (Dual SQLite / PostgreSQL)</span>
          </div>
        </div>
      </div>
    </div>
  );
}
