import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Heart, Droplets, Thermometer, User, AlertTriangle, CheckCircle, Activity, Clock
} from 'lucide-react';
import { api } from '../services/api';
import { formatLocalDateTime } from '../utils/dateTime';

export default function VitalsHistoryPage() {
  const [selectedPatientId, setSelectedPatientId] = useState<string>('');

  const { data: patientsData } = useQuery({
    queryKey: ['patients-list-vitals'],
    queryFn: () => api.getPatients({ size: 100 }),
  });

  const patients = patientsData?.items ?? [];
  const currentPatient = selectedPatientId || (patients.length > 0 ? patients[0].patient_id : '');

  const { data: vitalsData, isLoading } = useQuery({
    queryKey: ['patient-vitals-history', currentPatient],
    queryFn: () => api.getPatientVitals(currentPatient, 100),
    enabled: !!currentPatient,
    refetchInterval: 10000,
  });

  const vitals = vitalsData ?? [];

  const hrReadings = vitals.filter(v => v.heart_rate_bpm !== null);
  const spo2Readings = vitals.filter(v => v.spo2_percent !== null && v.spo2_percent > 0);
  const tempReadings = vitals.filter(v => v.temperature_c !== null && v.temperature_c > -50);

  const latestHR = hrReadings[0]?.heart_rate_bpm;
  const latestSpO2 = spo2Readings[0]?.spo2_percent;
  const latestTemp = tempReadings[0]?.temperature_c;

  const isHrCritical = latestHR === 0 || (latestHR != null && latestHR > 100);
  const isHrWarn = latestHR != null && latestHR > 0 && latestHR < 60;
  const isSpO2Critical = latestSpO2 != null && latestSpO2 < 90;
  const isSpO2Warn = latestSpO2 != null && latestSpO2 >= 90 && latestSpO2 < 95;
  const isTempCritical = latestTemp != null && latestTemp >= 38.0;
  const isTempWarn = latestTemp != null && ((latestTemp > 37.2 && latestTemp < 38.0) || latestTemp < 35.5);

  return (
    <div className="space-y-6 max-w-7xl">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-3 border-b border-clinical-border">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-clinical-text flex items-center gap-2">
            <Heart className="w-5 h-5 text-clinical-muted" />
            Longitudinal Vitals Trends
          </h1>
          <p className="text-clinical-muted text-xs mt-0.5">
            Physiological vital sign histories with clinical reference ranges for Heart Rate, SpO₂, and Temperature
          </p>
        </div>

        {/* Patient Selector */}
        <div className="flex items-center gap-2 bg-surface border border-clinical-border rounded-lg px-3 py-1.5 self-start sm:self-auto">
          <User className="w-4 h-4 text-clinical-muted" />
          <select
            className="bg-transparent text-xs text-clinical-text outline-none cursor-pointer font-medium"
            value={currentPatient}
            onChange={e => setSelectedPatientId(e.target.value)}
          >
            {patients.map(p => (
              <option key={p.patient_id} value={p.patient_id} className="bg-surface text-clinical-text">
                {p.patient_id} — {p.full_name}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Latest Vitals Overview Cards — Neutral flat cards; tint border only for active alert thresholds */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {/* Heart Rate */}
        <div
          className={`card p-5 ${
            isHrCritical
              ? 'border-[var(--status-crit-border)]'
              : isHrWarn
              ? 'border-[var(--status-warn-border)]'
              : ''
          }`}
        >
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-clinical-muted text-xs font-semibold uppercase tracking-wider">
              <Heart className="w-4 h-4" />
              Heart Rate (MAX30102)
            </div>
            <span className="text-[11px] font-mono tabular-nums text-clinical-muted">Ref: 60–100 bpm</span>
          </div>
          <div className="mt-3 flex items-baseline gap-1.5">
            <span className="text-3xl font-semibold font-mono tabular-nums tracking-tight text-clinical-text">
              {latestHR != null ? latestHR.toFixed(0) : '—'}
            </span>
            <span className="text-xs text-clinical-muted font-mono">BPM</span>
          </div>
          <div className="mt-2.5 text-xs">
            {latestHR == null ? (
              <span className="text-clinical-muted">No data received</span>
            ) : latestHR === 0 ? (
              <span className="badge-red font-semibold">
                <AlertTriangle className="w-3.5 h-3.5" /> Alert: 0 BPM (Probe detachment / Asystole)
              </span>
            ) : latestHR < 60 ? (
              <span className="badge-yellow">
                <AlertTriangle className="w-3.5 h-3.5" /> Bradycardia alert (&lt; 60 bpm)
              </span>
            ) : latestHR > 100 ? (
              <span className="badge-red">
                <AlertTriangle className="w-3.5 h-3.5" /> Tachycardia alert (&gt; 100 bpm)
              </span>
            ) : (
              <span className="badge-green">
                <CheckCircle className="w-3.5 h-3.5" /> Normal sinus rhythm range
              </span>
            )}
          </div>
        </div>

        {/* SpO2 */}
        <div
          className={`card p-5 ${
            isSpO2Critical
              ? 'border-[var(--status-crit-border)]'
              : isSpO2Warn
              ? 'border-[var(--status-warn-border)]'
              : ''
          }`}
        >
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-clinical-muted text-xs font-semibold uppercase tracking-wider">
              <Droplets className="w-4 h-4" />
              Blood Oxygen (SpO₂)
            </div>
            <span className="text-[11px] font-mono tabular-nums text-clinical-muted">Ref: ≥ 95%</span>
          </div>
          <div className="mt-3 flex items-baseline gap-1.5">
            <span className="text-3xl font-semibold font-mono tabular-nums tracking-tight text-clinical-text">
              {latestSpO2 != null ? `${latestSpO2.toFixed(1)}` : '—'}
            </span>
            <span className="text-xs text-clinical-muted font-mono">%</span>
          </div>
          <div className="mt-2.5 text-xs">
            {latestSpO2 == null ? (
              <span className="text-clinical-muted">No data received</span>
            ) : latestSpO2 < 90 ? (
              <span className="badge-red font-semibold">
                <AlertTriangle className="w-3.5 h-3.5" /> Severe Hypoxemia (&lt; 90%)
              </span>
            ) : latestSpO2 < 95 ? (
              <span className="badge-yellow">
                <AlertTriangle className="w-3.5 h-3.5" /> Borderline Saturation (90–94%)
              </span>
            ) : (
              <span className="badge-green">
                <CheckCircle className="w-3.5 h-3.5" /> Normal saturation level
              </span>
            )}
          </div>
        </div>

        {/* Temperature */}
        <div
          className={`card p-5 ${
            isTempCritical
              ? 'border-[var(--status-crit-border)]'
              : isTempWarn
              ? 'border-[var(--status-warn-border)]'
              : ''
          }`}
        >
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-clinical-muted text-xs font-semibold uppercase tracking-wider">
              <Thermometer className="w-4 h-4" />
              Temperature (DS18B20)
            </div>
            <span className="text-[11px] font-mono tabular-nums text-clinical-muted">Ref: 36.1–37.2°C</span>
          </div>
          <div className="mt-3 flex items-baseline gap-1.5">
            <span className="text-3xl font-semibold font-mono tabular-nums tracking-tight text-clinical-text">
              {latestTemp != null ? `${latestTemp.toFixed(1)}` : '—'}
            </span>
            <span className="text-xs text-clinical-muted font-mono">°C</span>
          </div>
          <div className="mt-2.5 text-xs">
            {latestTemp == null ? (
              <span className="text-clinical-muted">Sensor Disconnected</span>
            ) : latestTemp >= 38.0 ? (
              <span className="badge-red font-semibold">
                <AlertTriangle className="w-3.5 h-3.5" /> Pyrexia High Fever (&ge; 38.0°C)
              </span>
            ) : latestTemp > 37.2 ? (
              <span className="badge-yellow">
                <AlertTriangle className="w-3.5 h-3.5" /> Low-grade Elevation (37.3–37.9°C)
              </span>
            ) : latestTemp < 35.5 ? (
              <span className="badge-yellow">
                <AlertTriangle className="w-3.5 h-3.5" /> Hypothermia Risk (&lt; 35.5°C)
              </span>
            ) : (
              <span className="badge-green">
                <CheckCircle className="w-3.5 h-3.5" /> Normothermic baseline
              </span>
            )}
          </div>
        </div>
      </div>

      {/* Historical Telemetry Logs Table Card */}
      <div className="card p-0 overflow-hidden">
        <div className="p-4 border-b border-clinical-border bg-recessed flex items-center justify-between">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-clinical-text flex items-center gap-2">
            <Clock className="w-4 h-4 text-clinical-muted" />
            Telemetry Reading Log (<span className="tabular-nums">{vitals.length}</span> records)
          </h2>
          <span className="text-[11px] font-mono tabular-nums text-clinical-muted">Auto-refreshing every 10s</span>
        </div>

        {isLoading ? (
          <div className="text-clinical-muted text-xs text-center py-16 flex items-center justify-center gap-2">
            <Activity className="w-4 h-4 text-clinical-accent" />
            Loading historical vitals records…
          </div>
        ) : vitals.length === 0 ? (
          <div className="text-center py-16 text-clinical-muted text-xs">
            No telemetry records logged for this patient yet.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-clinical-border text-clinical-muted bg-recessed">
                  <th className="px-5 py-3 font-semibold uppercase tracking-wider">Timestamp (UTC)</th>
                  <th className="px-5 py-3 font-semibold uppercase tracking-wider">Heart Rate</th>
                  <th className="px-5 py-3 font-semibold uppercase tracking-wider">SpO₂</th>
                  <th className="px-5 py-3 font-semibold uppercase tracking-wider">Temperature</th>
                  <th className="px-5 py-3 font-semibold uppercase tracking-wider">Ingest Source</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-clinical-border">
                {vitals.map(v => {
                  const isCritical =
                    v.heart_rate_bpm === 0 ||
                    (v.spo2_percent !== null && v.spo2_percent < 90) ||
                    (v.temperature_c !== null && v.temperature_c >= 38.5);

                  return (
                    <tr
                      key={v.id}
                      className={`table-row ${isCritical ? 'bg-clinical-critical-bg' : ''}`}
                    >
                      <td className="px-5 py-3 font-mono tabular-nums text-clinical-muted">
                        {formatLocalDateTime(v.recorded_at || v.created_at)}
                      </td>
                      <td className="px-5 py-3">
                        {v.heart_rate_bpm != null ? (
                          <span
                            className={`font-mono tabular-nums font-semibold ${
                              v.heart_rate_bpm === 0
                                ? 'text-clinical-critical font-bold'
                                : v.heart_rate_bpm < 60 || v.heart_rate_bpm > 100
                                ? 'text-clinical-warning'
                                : 'text-clinical-text'
                            }`}
                          >
                            {v.heart_rate_bpm.toFixed(0)} BPM
                          </span>
                        ) : (
                          <span className="text-clinical-muted">—</span>
                        )}
                      </td>
                      <td className="px-5 py-3">
                        {v.spo2_percent != null ? (
                          <span
                            className={`font-mono tabular-nums font-semibold ${
                              v.spo2_percent < 90
                                ? 'text-clinical-critical font-bold'
                                : v.spo2_percent < 95
                                ? 'text-clinical-warning'
                                : 'text-clinical-text'
                            }`}
                          >
                            {v.spo2_percent.toFixed(1)}%
                          </span>
                        ) : (
                          <span className="text-clinical-muted">—</span>
                        )}
                      </td>
                      <td className="px-5 py-3">
                        {v.temperature_c != null ? (
                          <span
                            className={`font-mono tabular-nums font-semibold ${
                              v.temperature_c >= 38.0
                                ? 'text-clinical-critical font-bold'
                                : v.temperature_c > 37.2
                                ? 'text-clinical-warning'
                                : 'text-clinical-text'
                            }`}
                          >
                            {v.temperature_c.toFixed(1)}°C
                          </span>
                        ) : (
                          <span className="text-clinical-muted italic">Disconnected</span>
                        )}
                      </td>
                      <td className="px-5 py-3">
                        {v.is_simulated ? (
                          <span className="badge-gray text-[10px]">Simulated Stream</span>
                        ) : (
                          <span className="badge-green text-[10px]">Physical Edge Node</span>
                        )}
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
