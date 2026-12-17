import { useQuery } from '@tanstack/react-query';
import {
  Settings, Server, Info, Activity, Cpu, Heart, Thermometer, Droplet
} from 'lucide-react';
import { api } from '../services/api';
import { formatLocalDateTime } from '../utils/dateTime';

export default function SettingsPage() {
  const { data: settings, isLoading } = useQuery({ queryKey: ['settings'], queryFn: api.getSettings });
  const { data: health } = useQuery({ queryKey: ['health'], queryFn: api.getHealth, refetchInterval: 60_000 });

  return (
    <div className="space-y-6 max-w-4xl">
      <div className="pb-3 border-b border-clinical-border">
        <h1 className="text-xl font-bold text-clinical-text flex items-center gap-2">
          <Settings className="w-5 h-5 text-clinical-muted" />
          System Settings &amp; Clinical Configuration
        </h1>
        <p className="text-clinical-muted text-xs mt-0.5">
          Server runtime parameters, clinical alarm thresholds, and IoT hardware sensor profile
        </p>
      </div>

      {/* Grid of Settings Categories */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        {/* Server & Runtime Environment */}
        <div className="card space-y-4">
          <h2 className="section-title text-sm flex items-center gap-2">
            <Server className="w-4 h-4 text-clinical-muted" />
            Server Runtime &amp; Environment
          </h2>
          {isLoading ? (
            <div className="text-clinical-muted text-xs py-4">Loading server parameters…</div>
          ) : (
            <div className="space-y-2.5 text-xs">
              {[
                { label: 'Application Version', value: settings?.app_version ?? '1.0.0' },
                { label: 'Backend Framework', value: 'FastAPI (Python 3.12+ ASGI)' },
                {
                  label: 'Database Health',
                  value:
                    health?.database === 'postgresql'
                      ? 'PostgreSQL (Operational)'
                      : health?.database === 'sqlite'
                      ? 'SQLite (Operational)'
                      : health?.database === 'connected'
                      ? 'Connected (Operational)'
                      : 'Unavailable',
                },
                { label: 'Server Time', value: settings?.server_time ? formatLocalDateTime(settings.server_time) : '—' },
                { label: 'Total Ingested Records', value: settings?.total_records?.toLocaleString() ?? '—' },
                { label: 'Max ECG Samples / Batch', value: `${settings?.max_ecg_samples_per_batch ?? 10000} samples` },
                { label: 'Stale Telemetry Threshold', value: `${settings?.stale_reading_threshold_minutes ?? 15} minutes` },
              ].map(({ label, value }) => (
                <div key={label} className="flex items-center justify-between py-1.5 border-b border-clinical-border last:border-0">
                  <span className="text-clinical-muted font-medium">{label}</span>
                  <span className="text-clinical-text font-mono tabular-nums font-medium">{value}</span>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Clinical Alert Boundaries */}
        <div className="card space-y-4">
          <h2 className="section-title text-sm flex items-center gap-2">
            <Activity className="w-4 h-4 text-clinical-muted" />
            Clinical Vital Reference Ranges
          </h2>
          <div className="space-y-3 text-xs">
            <div className="p-3 rounded-lg border border-clinical-border bg-recessed">
              <div className="flex items-center justify-between font-semibold text-clinical-text mb-1">
                <span className="flex items-center gap-1.5">
                  <Heart className="w-3.5 h-3.5 text-clinical-critical" />
                  Heart Rate (BPM)
                </span>
                <span className="font-mono tabular-nums text-clinical-accent">60 – 100 BPM</span>
              </div>
              <p className="text-clinical-muted text-[11px]">
                Values &lt; 60 trigger <strong>Bradycardia</strong> alarm. Values &gt; 100 trigger <strong>Tachycardia</strong> alarm.
              </p>
            </div>

            <div className="p-3 rounded-lg border border-clinical-border bg-recessed">
              <div className="flex items-center justify-between font-semibold text-clinical-text mb-1">
                <span className="flex items-center gap-1.5">
                  <Droplet className="w-3.5 h-3.5 text-clinical-accent" />
                  Blood Oxygen Saturation (SpO₂)
                </span>
                <span className="font-mono tabular-nums text-clinical-accent">&ge; 95%</span>
              </div>
              <p className="text-clinical-muted text-[11px]">
                Values &lt; 95% trigger <strong>Hypoxia Warning</strong>. Values &lt; 90% trigger <strong>Critical Hypoxemia</strong>.
              </p>
            </div>

            <div className="p-3 rounded-lg border border-clinical-border bg-recessed">
              <div className="flex items-center justify-between font-semibold text-clinical-text mb-1">
                <span className="flex items-center gap-1.5">
                  <Thermometer className="w-3.5 h-3.5 text-clinical-warning" />
                  Body Temperature (°C)
                </span>
                <span className="font-mono tabular-nums text-clinical-accent">36.1 – 37.2 °C</span>
              </div>
              <p className="text-clinical-muted text-[11px]">
                Values &gt; 37.5°C trigger <strong>Fever Alert</strong>. Values &lt; 35.0°C trigger <strong>Hypothermia</strong>.
              </p>
            </div>
          </div>
        </div>
      </div>

      {/* Hardware Sensor & SIM800L Specifications */}
      <div className="card space-y-4">
        <h2 className="section-title text-sm flex items-center gap-2">
          <Cpu className="w-4 h-4 text-clinical-muted" />
          Hardware Acquisition &amp; Cellular Telemetry Profile
        </h2>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 text-xs">
          <div className="p-3.5 rounded-lg border border-clinical-border bg-recessed">
            <div className="font-semibold text-clinical-text mb-1">AD8232 ECG Sensor</div>
            <ul className="text-clinical-muted space-y-1 text-[11px] tabular-nums">
              <li>• Sampling rate: <strong className="text-clinical-text">250 Hz</strong> (4 ms interval)</li>
              <li>• Unit: <strong className="text-clinical-text">ADC Counts</strong> (0–4095, 12-bit)</li>
              <li>• Filter: 0.5–40 Hz 4th-order SOS Butterworth</li>
              <li>• Leads: RA, LA, RL (Right Leg Drive)</li>
            </ul>
          </div>

          <div className="p-3.5 rounded-lg border border-clinical-border bg-recessed">
            <div className="font-semibold text-clinical-text mb-1">MAX30102 &amp; DS18B20</div>
            <ul className="text-clinical-muted space-y-1 text-[11px]">
              <li>• SpO₂ calculation: Red &amp; IR ratio-of-ratios</li>
              <li>• HR detection: Peak-to-peak interval</li>
              <li>• Temp bus: 1-Wire Dallas on GPIO 4</li>
              <li>• Disconnect detection: null returned on open</li>
            </ul>
          </div>

          <div className="p-3.5 rounded-lg border border-clinical-border bg-recessed">
            <div className="font-semibold text-clinical-text mb-1">SIM800L GPRS &amp; SMS</div>
            <ul className="text-clinical-muted space-y-1 text-[11px]">
              <li>• Connection: Quad-band GSM 850/900/1800/1900</li>
              <li>• Protocol: HTTP POST /api/v1/ingest + PDU SMS</li>
              <li>• Security: X-Device-API-Key with SHA256/Bcrypt</li>
              <li>• Reliability: Flash batch buffer &amp; auto-retry</li>
            </ul>
          </div>
        </div>
      </div>

      {/* University Research Prototype Disclaimer */}
      <div className="card bg-recessed">
        <h2 className="section-title text-sm flex items-center gap-2 text-clinical-text">
          <Info className="w-4 h-4 text-clinical-muted" />
          University Engineering Prototype Disclaimer
        </h2>
        <p className="text-clinical-muted text-xs leading-relaxed mt-1">
          This system is an <strong className="text-clinical-text">educational engineering prototype</strong> developed for university research, demonstration, and evaluation of low-cost rural telehealth telemetry. It is not an FDA-cleared, CE-marked, or certified medical device. All measurements, ECG waveforms, and automated classification flags are for academic validation only and <strong className="text-clinical-text">must not be used</strong> for clinical diagnosis, life-critical decision making, or emergency patient monitoring.
        </p>
      </div>
    </div>
  );
}
