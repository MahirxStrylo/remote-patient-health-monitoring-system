import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import {
  Activity, Search, Filter, Eye, AlertTriangle, CheckCircle, Clock, Zap
} from 'lucide-react';
import { api } from '../services/api';
import { formatLocalDateTime } from '../utils/dateTime';

function SessionStatusBadge({ status }: { status: string }) {
  switch (status) {
    case 'Recording':
      return (
        <span className="badge-blue">
          <span className="w-1.5 h-1.5 rounded-full bg-current" />
          Live Recording
        </span>
      );
    case 'Completed':
      return (
        <span className="badge-green">
          <CheckCircle className="w-3.5 h-3.5" />
          Completed
        </span>
      );
    case 'Incomplete':
      return (
        <span className="badge-yellow">
          <AlertTriangle className="w-3.5 h-3.5" />
          Cellular Gaps
        </span>
      );
    default:
      return (
        <span className="badge-gray">
          <Clock className="w-3.5 h-3.5" />
          {status}
        </span>
      );
  }
}

export default function RecordingsPage() {
  const [statusFilter, setStatusFilter] = useState<string>('');
  const [searchTerm, setSearchTerm] = useState<string>('');

  const { data, isLoading } = useQuery({
    queryKey: ['ecg-sessions', statusFilter],
    queryFn: () => api.getECGSessions({ status: statusFilter || undefined, size: 100 }),
    refetchInterval: 30_000,
  });

  const sessions = data?.items ?? [];
  const filteredSessions = sessions.filter(s => {
    if (!searchTerm) return true;
    const term = searchTerm.toLowerCase();
    return (
      s.session_id.toLowerCase().includes(term) ||
      (s.patient_code && s.patient_code.toLowerCase().includes(term)) ||
      (s.patient_name && s.patient_name.toLowerCase().includes(term)) ||
      (s.device_code && s.device_code.toLowerCase().includes(term))
    );
  });

  return (
    <div className="space-y-6 max-w-7xl">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-3 border-b border-clinical-border">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-clinical-text flex items-center gap-2">
            <Activity className="w-5 h-5 text-clinical-muted" />
            ECG Recording Sessions
          </h1>
          <p className="text-clinical-muted text-xs mt-0.5">
            Chronological multi-batch physiological recordings grouped by patient edge node session
          </p>
        </div>
      </div>

      {/* Filter / Search Bar */}
      <div className="card p-3 flex flex-col sm:flex-row items-center justify-between gap-3">
        <div className="relative flex-1 w-full">
          <Search className="w-4 h-4 text-clinical-muted absolute left-3.5 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            className="input pl-10 text-xs w-full"
            placeholder="Search by session UUID, patient code, or device ID..."
            value={searchTerm}
            onChange={e => setSearchTerm(e.target.value)}
          />
        </div>

        <div className="flex items-center gap-2 w-full sm:w-auto">
          <Filter className="w-4 h-4 text-clinical-muted flex-shrink-0" />
          <select
            className="input py-1.5 text-xs font-medium w-full sm:w-auto"
            value={statusFilter}
            onChange={e => setStatusFilter(e.target.value)}
          >
            <option value="">All Statuses</option>
            <option value="Recording">Recording (Active)</option>
            <option value="Completed">Completed (Clean)</option>
            <option value="Incomplete">Incomplete (Cellular Gaps)</option>
          </select>
        </div>
      </div>

      {/* Sessions Table Card */}
      <div className="card p-0 overflow-hidden">
        {isLoading ? (
          <div className="text-clinical-muted text-xs text-center py-16 flex items-center justify-center gap-2">
            <Activity className="w-4 h-4 text-clinical-accent" />
            Synchronizing ECG session registry…
          </div>
        ) : filteredSessions.length === 0 ? (
          <div className="text-center py-16 px-4">
            <div className="w-12 h-12 rounded-full bg-recessed border border-clinical-border flex items-center justify-center mx-auto mb-3">
              <Zap className="w-6 h-6 text-clinical-muted" />
            </div>
            <div className="text-clinical-text font-medium text-sm">No ECG sessions match the current criteria.</div>
            <p className="text-clinical-muted text-xs mt-1">Run physical ESP32 hardware to upload telemetry batches.</p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-clinical-border bg-recessed text-clinical-muted">
                  <th className="px-5 py-3 font-semibold uppercase tracking-wider">Session Identifier</th>
                  <th className="px-5 py-3 font-semibold uppercase tracking-wider">Patient</th>
                  <th className="px-5 py-3 font-semibold uppercase tracking-wider">Status</th>
                  <th className="px-5 py-3 font-semibold uppercase tracking-wider">Batches / Samples</th>
                  <th className="px-5 py-3 font-semibold uppercase tracking-wider hidden md:table-cell">Started</th>
                  <th className="px-5 py-3 font-semibold uppercase tracking-wider text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-clinical-border">
                {filteredSessions.map(s => {
                  const durationSec = s.sampling_rate_hz > 0 ? (s.total_samples / s.sampling_rate_hz).toFixed(1) : '—';
                  return (
                    <tr key={s.session_id} className="table-row">
                      <td className="px-5 py-3.5">
                        <div className="font-mono tabular-nums font-semibold text-clinical-accent text-xs">
                          {s.session_id}
                        </div>
                        <div className="text-clinical-muted text-[11px] mt-0.5 tabular-nums">
                          {s.sampling_rate_hz} Hz · {s.unit || 'adc_counts'}
                          {s.is_simulated && <span className="ml-2 font-mono">(Simulated)</span>}
                        </div>
                      </td>

                      <td className="px-5 py-3.5">
                        <div className="text-clinical-text font-medium">
                          {s.patient_name || s.patient_code || `P${s.patient_id}`}
                        </div>
                        <div className="text-clinical-muted text-[11px] font-mono tabular-nums flex items-center gap-1.5 mt-0.5">
                          <span>{s.patient_code || 'P001'}</span>
                          <span>·</span>
                          <span>{s.device_code || 'ESP32-001'}</span>
                        </div>
                      </td>

                      <td className="px-5 py-3.5">
                        <SessionStatusBadge status={s.status} />
                      </td>

                      <td className="px-5 py-3.5">
                        <div className="font-mono tabular-nums text-clinical-text font-medium">
                          {s.total_batches} batch(es) · {s.total_samples} samples
                        </div>
                        <div className="text-clinical-muted text-[11px] font-mono tabular-nums mt-0.5">
                          ~{durationSec}s signal duration
                        </div>
                      </td>

                      <td className="px-5 py-3.5 text-clinical-muted text-[11px] hidden md:table-cell font-mono tabular-nums">
                        {formatLocalDateTime(s.started_at)}
                      </td>

                      <td className="px-5 py-3.5 text-right">
                        <Link
                          to={`/ecg/${s.session_id}`}
                          className="btn-secondary inline-flex items-center gap-1.5 px-2.5 py-1 text-xs"
                        >
                          <Eye className="w-3.5 h-3.5" />
                          <span>View Waveform</span>
                        </Link>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
