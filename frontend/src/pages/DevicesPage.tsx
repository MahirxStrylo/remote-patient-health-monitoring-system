import { useState, useEffect } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import {
  Cpu, Plus, AlertCircle, X, Clock, WifiOff, Copy, Eye, EyeOff, RotateCw, ShieldAlert, Key, Edit3, Smartphone, Radio, Server
} from 'lucide-react';
import { api } from '../services/api';
import type { Device, DeviceCreate, DeviceUpdate, DeviceKeyRotateResponse } from '../types';
import { formatDistanceToNow, differenceInMinutes } from 'date-fns';
import DeviceStatusPage from './DeviceStatusPage';
import SystemStatusPage from './SystemStatusPage';

function DeviceStatusBadge({ lastSeen, isActive }: { lastSeen: string | null; isActive: boolean }) {
  if (!isActive) return <span className="badge-red"><ShieldAlert className="w-3 h-3" />Revoked</span>;
  if (!lastSeen) return <span className="badge-gray"><WifiOff className="w-3 h-3" />Never Seen</span>;
  const mins = differenceInMinutes(new Date(), new Date(lastSeen));
  if (mins < 10) return (
    <span className="badge-green">
      <span className="w-1.5 h-1.5 rounded-full bg-current" />
      Online
    </span>
  );
  if (mins < 60) return <span className="badge-yellow tabular-nums"><Clock className="w-3 h-3" />Stale (&lt;60m)</span>;
  return <span className="badge-red"><WifiOff className="w-3 h-3" />Offline</span>;
}

function ApiKeyDisplay({ apiKey, title = "New Device API Key" }: { apiKey: string; title?: string }) {
  const [visible, setVisible] = useState(false);
  const [copied, setCopied] = useState(false);
  const copy = () => {
    navigator.clipboard.writeText(apiKey);
    setCopied(true);
    setTimeout(() => setCopied(false), 2500);
  };
  return (
    <div className="bg-recessed border border-clinical-border rounded-xl p-4 mt-3">
      <div className="text-xs text-clinical-warning font-semibold mb-2 flex items-center gap-1.5">
        <Key className="w-4 h-4" />
        {title} — Copy into ESP32 firmware now. It cannot be shown again.
      </div>
      <div className="flex items-center gap-2">
        <code className="flex-1 font-mono text-xs text-clinical-success break-all bg-surface px-3 py-2 rounded-lg border border-clinical-border">
          {visible ? apiKey : '•'.repeat(40)}
        </code>
        <button
          onClick={() => setVisible(v => !v)}
          className="btn-secondary text-xs p-2"
          title={visible ? 'Hide secret' : 'Reveal secret'}
        >
          {visible ? <EyeOff className="w-3.5 h-3.5" /> : <Eye className="w-3.5 h-3.5" />}
        </button>
        <button
          onClick={copy}
          className="btn-primary text-xs px-3 py-2"
          title="Copy key"
        >
          <Copy className="w-3.5 h-3.5" />
          {copied ? 'Copied' : 'Copy'}
        </button>
      </div>
      {copied && <div className="text-xs text-clinical-success mt-2 font-mono">✓ Secret copied to clipboard successfully!</div>}
    </div>
  );
}

function AddDeviceModal({ onClose, onCreated }: { onClose: () => void; onCreated: (d: Device) => void }) {
  const qc = useQueryClient();
  const [form, setForm] = useState<DeviceCreate>({ device_id: '' });
  const [error, setError] = useState('');

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [onClose]);

  const mutation = useMutation({
    mutationFn: (data: DeviceCreate) => api.createDevice(data),
    onSuccess: (d) => {
      qc.invalidateQueries({ queryKey: ['devices'] });
      onCreated(d);
    },
    onError: (e: any) => setError(e.response?.data?.detail || e.message || 'Failed to create device.'),
  });

  return (
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 p-4">
      <div className="card w-full max-w-md">
        <div className="flex items-center justify-between pb-3.5 mb-4 border-b border-clinical-border">
          <div>
            <h2 className="text-clinical-text font-semibold text-base flex items-center gap-2">
              <Cpu className="w-4 h-4 text-clinical-accent" />
              Provision Edge IoT Device
            </h2>
            <p className="text-clinical-muted text-xs mt-0.5">Generates cryptographic device identity and API key.</p>
          </div>
          <button onClick={onClose} className="p-1 rounded text-clinical-muted hover:text-clinical-text hover:bg-recessed">
            <X className="w-4 h-4" />
          </button>
        </div>

        {error && (
          <div className="text-clinical-critical text-xs mb-4 p-3 bg-clinical-critical-bg border border-[var(--status-crit-border)] rounded-lg flex items-center gap-2">
            <AlertCircle className="w-4 h-4 flex-shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={e => { e.preventDefault(); mutation.mutate(form); }} className="space-y-4">
          <div>
            <label className="label">Device Hardware Identifier *</label>
            <input
              className="input font-mono tabular-nums"
              placeholder="e.g. ESP32-002"
              value={form.device_id}
              onChange={e => setForm(f => ({ ...f, device_id: e.target.value.toUpperCase() }))}
              required
            />
            <span className="text-[10px] text-clinical-muted mt-1 block">Must match `DEVICE_ID` defined in ESP32 firmware.</span>
          </div>

          <div>
            <label className="label">Location / Deployment Note</label>
            <input
              className="input"
              placeholder="e.g. Ward 2, Rural Health Post Sylhet"
              onChange={e => setForm(f => ({ ...f, description: e.target.value || undefined }))}
            />
          </div>

          <div>
            <label className="label">SIM800L SIM Phone Number (Optional)</label>
            <input
              className="input font-mono tabular-nums"
              placeholder="e.g. +8801812345678"
              onChange={e => setForm(f => ({ ...f, sim_phone_number: e.target.value || undefined }))}
            />
            <span className="text-[10px] text-clinical-muted mt-1 block">Phone number of SIM card inserted inside SIM800L GSM modem.</span>
          </div>

          <div className="flex gap-3 pt-3 border-t border-clinical-border">
            <button type="button" className="btn-secondary flex-1" onClick={onClose}>Cancel</button>
            <button
              type="submit"
              className="btn-primary flex-1"
              disabled={mutation.isPending || !form.device_id.trim()}
            >
              {mutation.isPending ? 'Provisioning…' : 'Generate Identity'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

function EditDeviceModal({ device, onClose }: { device: Device; onClose: () => void }) {
  const qc = useQueryClient();
  const [form, setForm] = useState<DeviceUpdate>({
    description: device.description ?? '',
    sim_phone_number: device.sim_phone_number ?? '',
    patient_id: device.patient_id,
    is_active: device.is_active,
  });
  const [error, setError] = useState('');

  const { data: patientsData } = useQuery({
    queryKey: ['patients-for-device-edit'],
    queryFn: () => api.getPatients({ size: 200 }),
  });

  const mutation = useMutation({
    mutationFn: () =>
      api.updateDevice(device.device_id, {
        description: form.description?.trim() || undefined,
        sim_phone_number: form.sim_phone_number?.trim() || null,
        patient_id: form.patient_id ?? null,
        is_active: form.is_active,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['devices'] });
      qc.invalidateQueries({ queryKey: ['conversations'] });
      onClose();
    },
    onError: (e: any) => setError(e.response?.data?.detail || e.message || 'Failed to update device.'),
  });

  return (
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 p-4">
      <div className="card w-full max-w-md">
        <div className="flex items-center justify-between pb-3.5 mb-4 border-b border-clinical-border">
          <div>
            <h2 className="text-clinical-text font-semibold text-base flex items-center gap-2">
              <Edit3 className="w-4 h-4 text-clinical-accent" />
              Configure Device {device.device_id}
            </h2>
            <p className="text-clinical-muted text-xs mt-0.5">Bind registered patient and SIM800L phone number.</p>
          </div>
          <button onClick={onClose} className="p-1 rounded text-clinical-muted hover:text-clinical-text hover:bg-recessed">
            <X className="w-4 h-4" />
          </button>
        </div>

        {error && (
          <div className="text-clinical-critical text-xs mb-4 p-3 bg-clinical-critical-bg border border-[var(--status-crit-border)] rounded-lg">
            {error}
          </div>
        )}

        <form onSubmit={e => { e.preventDefault(); mutation.mutate(); }} className="space-y-4">
          <div>
            <label className="label">Assigned Patient</label>
            <select
              className="input text-xs"
              value={form.patient_id ?? ''}
              onChange={e => setForm(f => ({ ...f, patient_id: e.target.value ? Number(e.target.value) : null }))}
            >
              <option value="">Unassigned</option>
              {patientsData?.items.map(p => (
                <option key={p.id} value={p.id}>
                  {p.patient_id} — {p.full_name} {p.phone_number ? `(${p.phone_number})` : ''}
                </option>
              ))}
            </select>
            <span className="text-[10px] text-clinical-muted mt-1 block">
              Enforces one registered ESP32/SIM800L device per patient. Unassign an existing device before reassigning.
            </span>
          </div>

          <div>
            <label className="label">SIM800L SIM Phone Number</label>
            <input
              className="input font-mono tabular-nums text-xs"
              placeholder="e.g. +8801812345678"
              value={form.sim_phone_number ?? ''}
              onChange={e => setForm(f => ({ ...f, sim_phone_number: e.target.value }))}
            />
          </div>

          <div>
            <label className="label">Location / Description</label>
            <input
              className="input text-xs"
              value={form.description ?? ''}
              onChange={e => setForm(f => ({ ...f, description: e.target.value }))}
            />
          </div>

          <div className="flex gap-3 pt-3 border-t border-clinical-border">
            <button type="button" className="btn-secondary flex-1 text-xs" onClick={onClose}>Cancel</button>
            <button type="submit" className="btn-primary flex-1 text-xs" disabled={mutation.isPending}>
              {mutation.isPending ? 'Saving…' : 'Save Configuration'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

export default function DevicesPage() {
  const qc = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const rawTab = searchParams.get('tab');
  const activeTab: 'registry' | 'health' | 'system' =
    rawTab === 'health' || rawTab === 'system' ? rawTab : 'registry';

  const [showAdd, setShowAdd] = useState(false);
  const [editingDevice, setEditingDevice] = useState<Device | null>(null);
  const [newDeviceKey, setNewDeviceKey] = useState<{ deviceId: string; plainKey: string } | null>(null);
  const [rotatedKey, setRotatedKey] = useState<DeviceKeyRotateResponse | null>(null);

  const { data: devices, isLoading } = useQuery({
    queryKey: ['devices'],
    queryFn: () => api.getDevices(),
    enabled: activeTab === 'registry',
  });

  const rotateMutation = useMutation({
    mutationFn: (deviceId: string) => api.rotateDeviceKey(deviceId),
    onSuccess: (data) => {
      setRotatedKey(data);
      qc.invalidateQueries({ queryKey: ['devices'] });
    },
  });

  const revokeMutation = useMutation({
    mutationFn: (deviceId: string) => api.revokeDeviceKey(deviceId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['devices'] });
    },
  });

  const handleRotate = (d: Device) => {
    if (confirm(`Rotate API key for ${d.device_id}? The previous key will stop working immediately.`)) {
      rotateMutation.mutate(d.device_id);
    }
  };

  const handleRevoke = (d: Device) => {
    if (confirm(`Revoke API key for ${d.device_id}? All telemetry ingestion from this device will be blocked.`)) {
      revokeMutation.mutate(d.device_id);
    }
  };

  return (
    <div className="space-y-6 max-w-7xl">
      {/* Header Bar */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-3 border-b border-clinical-border">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-clinical-text flex items-center gap-2">
            <Cpu className="w-5 h-5 text-clinical-muted" />
            Devices &amp; Diagnostics
          </h1>
          <p className="text-clinical-muted text-xs mt-0.5">
            Cryptographic key management, node heartbeat telemetry, and cloud server diagnostics
          </p>
        </div>

        {activeTab === 'registry' && (
          <button className="btn-primary text-xs self-start sm:self-auto" onClick={() => setShowAdd(true)}>
            <Plus className="w-4 h-4" />
            Provision New Node
          </button>
        )}
      </div>

      {/* Unified Internal Tabs */}
      <div className="flex items-center gap-2 border-b border-clinical-border overflow-x-auto">
        {(
          [
            { id: 'registry', label: 'Device Registry', icon: Cpu },
            { id: 'health', label: 'Telemetry Health', icon: Radio },
            { id: 'system', label: 'System Status', icon: Server },
          ] as const
        ).map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            type="button"
            onClick={() => setSearchParams(id === 'registry' ? {} : { tab: id })}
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

      {activeTab === 'health' && <DeviceStatusPage embedded />}
      {activeTab === 'system' && <SystemStatusPage embedded />}

      {activeTab === 'registry' && (
        <>

      {/* Secret Display Banner (Newly Provisioned Key) */}
      {newDeviceKey && (
        <div className="card p-4 border-[var(--status-success-border)] bg-clinical-success-bg space-y-2">
          <div className="flex items-center justify-between">
            <span className="font-semibold text-xs text-clinical-success">
              ✓ Hardware Node {newDeviceKey.deviceId} Provisioned
            </span>
            <button onClick={() => setNewDeviceKey(null)} className="text-clinical-muted hover:text-clinical-text">
              <X className="w-4 h-4" />
            </button>
          </div>
          <ApiKeyDisplay apiKey={newDeviceKey.plainKey} title={`Device ${newDeviceKey.deviceId} Secret`} />
        </div>
      )}

      {/* Secret Display Banner (Rotated Key) */}
      {rotatedKey && (
        <div className="card p-4 border-clinical-accent-border bg-clinical-accent-soft space-y-2">
          <div className="flex items-center justify-between">
            <span className="font-semibold text-xs text-clinical-accent">
              ✓ API Key Rotated for {rotatedKey.device_id}
            </span>
            <button onClick={() => setRotatedKey(null)} className="text-clinical-muted hover:text-clinical-text">
              <X className="w-4 h-4" />
            </button>
          </div>
          <ApiKeyDisplay apiKey={rotatedKey.plain_api_key} title="New Rotated API Key" />
        </div>
      )}

      {/* Devices Table Card */}
      <div className="card p-0 overflow-hidden">
        {isLoading ? (
          <div className="text-clinical-muted text-xs text-center py-16 flex items-center justify-center gap-2">
            <Cpu className="w-4 h-4 text-clinical-accent" />
            Scanning edge hardware nodes…
          </div>
        ) : !devices?.length ? (
          <div className="text-center py-16 px-4">
            <Cpu className="w-10 h-10 text-clinical-muted mx-auto mb-3" />
            <div className="text-clinical-text font-medium text-sm">No hardware devices provisioned yet.</div>
            <p className="text-clinical-muted text-xs mt-1">Register your first ESP32 node to generate an ingestion key.</p>
            <button className="btn-primary text-xs mt-4" onClick={() => setShowAdd(true)}>
              Provision First Device
            </button>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-clinical-border bg-recessed text-clinical-muted">
                  <th className="px-5 py-3 font-semibold uppercase tracking-wider">Device ID</th>
                  <th className="px-5 py-3 font-semibold uppercase tracking-wider">Heartbeat</th>
                  <th className="px-5 py-3 font-semibold uppercase tracking-wider">API Key Index</th>
                  <th className="px-5 py-3 font-semibold uppercase tracking-wider hidden md:table-cell">Assigned Patient</th>
                  <th className="px-5 py-3 font-semibold uppercase tracking-wider hidden lg:table-cell">Last Seen</th>
                  <th className="px-5 py-3 font-semibold uppercase tracking-wider text-right">Security Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-clinical-border">
                {devices.map(d => (
                  <tr key={d.id} className="table-row">
                    <td className="px-5 py-3.5">
                      <div className="font-mono tabular-nums font-semibold text-clinical-accent text-xs">{d.device_id}</div>
                      {d.description && <div className="text-clinical-muted text-[11px] mt-0.5">{d.description}</div>}
                    </td>

                    <td className="px-5 py-3.5">
                      <DeviceStatusBadge lastSeen={d.last_seen} isActive={d.is_active} />
                    </td>

                    <td className="px-5 py-3.5 font-mono tabular-nums text-xs">
                      {d.api_key_prefix ? (
                        <span className="flex items-center gap-1.5 text-clinical-text">
                          <Key className="w-3.5 h-3.5 text-clinical-muted" />
                          {d.api_key_prefix}…
                        </span>
                      ) : (
                        <span className="text-clinical-muted">Legacy Hash</span>
                      )}
                    </td>

                    <td className="px-5 py-3.5 text-clinical-text hidden md:table-cell">
                      {d.patient_id ? (
                        <span className="font-mono tabular-nums text-clinical-accent font-medium">Patient #{d.patient_id}</span>
                      ) : (
                        <span className="text-clinical-muted italic">Unassigned</span>
                      )}
                      {d.sim_phone_number && (
                        <div className="text-[11px] text-clinical-muted font-mono tabular-nums mt-0.5 flex items-center gap-1">
                          <Smartphone className="w-3 h-3 text-clinical-success" />
                          {d.sim_phone_number}
                        </div>
                      )}
                    </td>

                    <td className="px-5 py-3.5 text-clinical-muted text-[11px] hidden lg:table-cell font-mono tabular-nums">
                      {d.last_seen ? formatDistanceToNow(new Date(d.last_seen), { addSuffix: true }) : 'Never'}
                    </td>

                    <td className="px-5 py-3.5 text-right space-x-2">
                      <button
                        onClick={() => setEditingDevice(d)}
                        className="btn-secondary text-xs py-1 px-2.5 inline-flex items-center gap-1"
                        title="Edit assignment and SIM phone number"
                      >
                        <Edit3 className="w-3 h-3 text-clinical-muted" />
                        Configure
                      </button>

                      <button
                        onClick={() => handleRotate(d)}
                        className="btn-secondary text-xs py-1 px-2.5 inline-flex items-center gap-1"
                        title="Rotate device secret"
                      >
                        <RotateCw className="w-3 h-3 text-clinical-muted" />
                        Rotate
                      </button>

                      {d.is_active && (
                        <button
                          onClick={() => handleRevoke(d)}
                          className="btn-secondary text-xs py-1 px-2.5 inline-flex items-center gap-1 text-clinical-critical border-[var(--status-crit-border)] hover:bg-clinical-critical-bg"
                          title="Revoke device access"
                        >
                          <ShieldAlert className="w-3 h-3" />
                          Revoke
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {showAdd && (
        <AddDeviceModal
          onClose={() => setShowAdd(false)}
          onCreated={d => {
            if (d.plain_api_key) {
              setNewDeviceKey({ deviceId: d.device_id, plainKey: d.plain_api_key });
            }
            setShowAdd(false);
          }}
        />
      )}
      {editingDevice && (
        <EditDeviceModal
          device={editingDevice}
          onClose={() => setEditingDevice(null)}
        />
      )}
        </>
      )}
    </div>
  );
}
