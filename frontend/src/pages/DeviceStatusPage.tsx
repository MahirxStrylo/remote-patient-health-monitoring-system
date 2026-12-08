import { useQuery } from '@tanstack/react-query';
import {
  Cpu, CheckCircle, Clock, WifiOff, RefreshCw, Key, AlertCircle, HardDrive
} from 'lucide-react';
import { api } from '../services/api';
import { differenceInMinutes, formatDistanceToNow } from 'date-fns';

export default function DeviceStatusPage({ embedded = false }: { embedded?: boolean }) {
  const { data: devices, isLoading, refetch, isFetching } = useQuery({
    queryKey: ['devices-status'],
    queryFn: api.getDevices,
    refetchInterval: 15000,
  });

  const allDevices = devices ?? [];
  const onlineCount = allDevices.filter(d => d.is_active && d.last_seen && differenceInMinutes(new Date(), new Date(d.last_seen)) < 10).length;
  const staleCount = allDevices.filter(d => d.is_active && d.last_seen && differenceInMinutes(new Date(), new Date(d.last_seen)) >= 10 && differenceInMinutes(new Date(), new Date(d.last_seen)) < 60).length;
  const offlineCount = allDevices.filter(d => !d.is_active || !d.last_seen || differenceInMinutes(new Date(), new Date(d.last_seen)) >= 60).length;

  return (
    <div className="space-y-6 max-w-7xl">
      {/* Header */}
      {!embedded ? (
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 pb-3 border-b border-clinical-border">
          <div>
            <h1 className="text-xl font-bold text-clinical-text flex items-center gap-2">
              <Cpu className="w-5 h-5 text-clinical-muted" />
              Device Telemetry &amp; Health
            </h1>
            <p className="text-clinical-muted text-xs mt-0.5">
              Real-time heartbeat monitoring, firmware versions, and cellular gateway connection state
            </p>
          </div>
          <button
            onClick={() => refetch()}
            disabled={isFetching}
            className="btn-secondary text-xs flex items-center gap-2 self-start sm:self-auto"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${isFetching ? 'animate-spin text-clinical-accent' : ''}`} />
            Refresh Status
          </button>
        </div>
      ) : (
        <div className="flex justify-end">
          <button
            onClick={() => refetch()}
            disabled={isFetching}
            className="btn-secondary text-xs flex items-center gap-2"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${isFetching ? 'animate-spin text-clinical-accent' : ''}`} />
            Refresh Status
          </button>
        </div>
      )}

      {/* KPI Cards — Neutral cards with soft semantic dot/badge indicators */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div className="card p-5">
          <div className="flex items-center justify-between">
            <span className="text-clinical-muted text-xs font-semibold uppercase tracking-wider">Reporting (Online)</span>
            <span className="badge-green"><CheckCircle className="w-3.5 h-3.5" />Live</span>
          </div>
          <div className="text-3xl font-semibold text-clinical-text mt-3 font-mono tabular-nums">{onlineCount}</div>
          <div className="text-xs text-clinical-muted mt-1">Heartbeat within last 10 minutes</div>
        </div>

        <div className="card p-5">
          <div className="flex items-center justify-between">
            <span className="text-clinical-muted text-xs font-semibold uppercase tracking-wider">Delayed (Stale)</span>
            <span className="badge-yellow"><Clock className="w-3.5 h-3.5" />Delayed</span>
          </div>
          <div className="text-3xl font-semibold text-clinical-text mt-3 font-mono tabular-nums">{staleCount}</div>
          <div className="text-xs text-clinical-muted mt-1">No transmission for 10–60 min</div>
        </div>

        <div className="card p-5">
          <div className="flex items-center justify-between">
            <span className="text-clinical-muted text-xs font-semibold uppercase tracking-wider">Offline / Inactive</span>
            <span className="badge-red"><WifiOff className="w-3.5 h-3.5" />Offline</span>
          </div>
          <div className="text-3xl font-semibold text-clinical-text mt-3 font-mono tabular-nums">{offlineCount}</div>
          <div className="text-xs text-clinical-muted mt-1">&gt; 1 hour or revoked API key</div>
        </div>
      </div>

      {/* Grid of Devices */}
      <div className="card p-0 overflow-hidden">
        <div className="p-4 border-b border-clinical-border bg-recessed flex items-center justify-between">
          <span className="text-sm font-semibold text-clinical-text">Monitored Hardware Endpoints</span>
          <span className="text-xs text-clinical-muted font-mono tabular-nums">{allDevices.length} registered</span>
        </div>

        {isLoading ? (
          <div className="text-clinical-muted text-xs text-center py-16 flex items-center justify-center gap-2">
            <Cpu className="w-4 h-4 text-clinical-accent" />
            Scanning device endpoints…
          </div>
        ) : allDevices.length === 0 ? (
          <div className="text-center py-16">
            <AlertCircle className="w-10 h-10 text-clinical-muted mx-auto mb-3" />
            <div className="text-clinical-text font-medium text-sm">No hardware endpoints detected.</div>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-clinical-border font-semibold text-clinical-muted uppercase bg-recessed">
                  <th className="px-5 py-3.5">Device Identifier</th>
                  <th className="px-5 py-3.5">Connection State</th>
                  <th className="px-5 py-3.5">Firmware</th>
                  <th className="px-5 py-3.5">Key Prefix</th>
                  <th className="px-5 py-3.5">Last Transmission</th>
                  <th className="px-5 py-3.5">Assigned Patient</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-clinical-border">
                {allDevices.map(d => {
                  const mins = d.last_seen ? differenceInMinutes(new Date(), new Date(d.last_seen)) : null;
                  const isOnline = d.is_active && mins !== null && mins < 10;
                  const isStale = d.is_active && mins !== null && mins >= 10 && mins < 60;

                  return (
                    <tr key={d.device_id} className="table-row">
                      <td className="px-5 py-4">
                        <div className="font-mono tabular-nums text-sm text-clinical-accent font-medium">{d.device_id}</div>
                        {d.description && <div className="text-clinical-muted text-xs mt-0.5">{d.description}</div>}
                      </td>

                      <td className="px-5 py-4">
                        {isOnline ? (
                          <span className="badge-green">
                            <span className="w-1.5 h-1.5 rounded-full bg-current" />
                            Live (GPRS)
                          </span>
                        ) : isStale ? (
                          <span className="badge-yellow tabular-nums">
                            <Clock className="w-3 h-3" />
                            Stale ({mins}m ago)
                          </span>
                        ) : (
                          <span className="badge-red">
                            <WifiOff className="w-3 h-3" />
                            Offline
                          </span>
                        )}
                        {!d.is_active && (
                          <span className="ml-2 badge-gray text-xs">Revoked</span>
                        )}
                      </td>

                      <td className="px-5 py-4 font-mono tabular-nums text-xs text-clinical-text">
                        {d.firmware_version ?? 'ESP32-FW-1.0.4'}
                      </td>

                      <td className="px-5 py-4 font-mono tabular-nums text-xs text-clinical-muted">
                        {d.api_key_prefix ? (
                          <span className="flex items-center gap-1 text-clinical-text">
                            <Key className="w-3 h-3 text-clinical-muted" />
                            {d.api_key_prefix}
                          </span>
                        ) : (
                          <span className="text-clinical-muted">Legacy Key</span>
                        )}
                      </td>

                      <td className="px-5 py-4 text-xs tabular-nums">
                        <div className="text-clinical-text">
                          {d.last_seen ? formatDistanceToNow(new Date(d.last_seen), { addSuffix: true }) : 'Never'}
                        </div>
                        {d.last_batch_id && (
                          <div className="font-mono text-clinical-muted text-[11px] mt-0.5 truncate max-w-[180px]">
                            {d.last_batch_id}
                          </div>
                        )}
                      </td>

                      <td className="px-5 py-4 text-sm text-clinical-text">
                        {d.patient_id ? (
                          <span className="text-clinical-accent font-mono tabular-nums text-xs">Patient DB #{d.patient_id}</span>
                        ) : (
                          <span className="text-clinical-muted text-xs italic">Unassigned</span>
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

      {/* Cellular Relay Protocol Guide */}
      <div className="card bg-recessed">
        <h2 className="section-title text-sm flex items-center gap-2">
          <HardDrive className="w-4 h-4 text-clinical-muted" />
          SIM800L 2G/GPRS Connectivity Specifications
        </h2>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mt-3 text-xs text-clinical-muted">
          <div className="space-y-1">
            <span className="font-semibold text-clinical-text">Baud Rate &amp; Modem:</span>
            <p>SIM800L UART communicating at 9600–115200 baud via HardwareSerial2 on ESP32 (GPIO16 RX, GPIO17 TX).</p>
          </div>
          <div className="space-y-1">
            <span className="font-semibold text-clinical-text">TLS Encryption Note:</span>
            <p>SIM800 firmware only supports SSLv3/TLS1.0. Direct cloud HTTPS is proxied through our Cloudflare Worker relay to Render.</p>
          </div>
          <div className="space-y-1">
            <span className="font-semibold text-clinical-text">Idempotency Retry:</span>
            <p>ESP32 retains unacknowledged batch in flash and retransmits upon signal recovery with unchanged batch UUID.</p>
          </div>
        </div>
      </div>
    </div>
  );
}
