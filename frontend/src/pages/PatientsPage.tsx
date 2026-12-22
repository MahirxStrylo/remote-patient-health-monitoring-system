import { useState, useEffect } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import {
  Users, Plus, Search, ChevronRight, Archive, User, AlertCircle, X, Radio,
  KeyRound, Edit3, Heart, Droplets, Thermometer, Clock
} from 'lucide-react';
import { api } from '../services/api';
import type { Patient, PatientCreate, PatientUpdate } from '../types';
import { formatLocalDateTime } from '../utils/dateTime';

function AddPatientModal({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const [form, setForm] = useState<PatientCreate>({ patient_id: '', full_name: '' });
  const [error, setError] = useState('');

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [onClose]);

  const mutation = useMutation({
    mutationFn: (data: PatientCreate) => api.createPatient(data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['patients'] });
      onClose();
    },
    onError: (e: any) => {
      setError(e.response?.data?.detail || e.message || 'Failed to add patient.');
    },
  });

  return (
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 p-4">
      <div className="card w-full max-w-md">
        <div className="flex items-center justify-between pb-3.5 mb-4 border-b border-clinical-border">
          <div>
            <h2 className="text-clinical-text font-semibold text-base flex items-center gap-2">
              <Users className="w-4 h-4 text-clinical-accent" />
              Register Rural Patient
            </h2>
            <p className="text-clinical-muted text-xs mt-0.5">Enrolls patient into rural telehealth tracking index.</p>
          </div>
          <button
            onClick={onClose}
            className="p-1 rounded-lg text-clinical-muted hover:text-clinical-text hover:bg-recessed transition-colors"
          >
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
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="label">Patient Code / ID *</label>
              <input
                className="input font-mono tabular-nums"
                placeholder="e.g. P002"
                value={form.patient_id}
                onChange={e => setForm(f => ({ ...f, patient_id: e.target.value.toUpperCase() }))}
                required
              />
            </div>

            <div>
              <label className="label">Portal PIN (4–8 chars)</label>
              <input
                className="input font-mono tabular-nums"
                type="password"
                placeholder="Optional PIN"
                minLength={4}
                maxLength={32}
                value={form.portal_pin ?? ''}
                onChange={e => setForm(f => ({ ...f, portal_pin: e.target.value || undefined }))}
              />
            </div>
          </div>

          <div>
            <label className="label">Full Legal Name *</label>
            <input
              className="input"
              placeholder="e.g. Ayesha Begum"
              value={form.full_name}
              onChange={e => setForm(f => ({ ...f, full_name: e.target.value }))}
              required
            />
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="label">Age (Years)</label>
              <input
                className="input font-mono tabular-nums"
                type="number"
                placeholder="e.g. 52"
                min={1}
                max={120}
                onChange={e => setForm(f => ({ ...f, age: e.target.value ? parseInt(e.target.value) : undefined }))}
              />
            </div>

            <div>
              <label className="label">Mobile Phone (SMS)</label>
              <input
                className="input font-mono tabular-nums"
                placeholder="e.g. +8801712345678"
                onChange={e => setForm(f => ({ ...f, phone_number: e.target.value || undefined }))}
              />
            </div>
          </div>

          <div>
            <label className="label">Clinical Intake Notes (Optional)</label>
            <textarea
              className="input h-20 resize-none"
              placeholder="e.g. Patient has history of hypertension, resides in rural clinic sector 3."
              onChange={e => setForm(f => ({ ...f, notes: e.target.value || undefined }))}
            />
          </div>

          <div className="flex gap-3 pt-3 border-t border-clinical-border">
            <button type="button" className="btn-secondary flex-1" onClick={onClose}>
              Cancel
            </button>
            <button
              type="submit"
              className="btn-primary flex-1"
              disabled={mutation.isPending || !form.patient_id.trim() || !form.full_name.trim()}
            >
              {mutation.isPending ? 'Registering…' : 'Register Patient'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

function EditPatientModal({ patient, onClose }: { patient: Patient; onClose: () => void }) {
  const qc = useQueryClient();
  const [form, setForm] = useState<PatientUpdate>({
    full_name: patient.full_name,
    age: patient.age ?? undefined,
    phone_number: patient.phone_number ?? undefined,
    notes: patient.notes ?? undefined,
    is_archived: patient.is_archived,
    portal_pin: '',
  });
  const [error, setError] = useState('');

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [onClose]);

  const mutation = useMutation({
    mutationFn: (payload: PatientUpdate) => api.updatePatient(patient.patient_id, payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['patients'] });
      qc.invalidateQueries({ queryKey: ['patient', patient.patient_id] });
      onClose();
    },
    onError: (e: any) => {
      setError(e.response?.data?.detail || e.message || 'Failed to update patient.');
    },
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned: PatientUpdate = {
      full_name: form.full_name,
      age: form.age,
      phone_number: form.phone_number || null,
      notes: form.notes,
      is_archived: form.is_archived,
    };
    if (form.portal_pin && form.portal_pin.trim()) {
      cleaned.portal_pin = form.portal_pin.trim();
    }
    mutation.mutate(cleaned);
  };

  return (
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 p-4">
      <div className="card w-full max-w-md">
        <div className="flex items-center justify-between pb-3.5 mb-4 border-b border-clinical-border">
          <div>
            <h2 className="text-clinical-text font-semibold text-base flex items-center gap-2">
              <Edit3 className="w-4 h-4 text-clinical-accent" />
              Edit Patient · {patient.patient_id}
            </h2>
            <p className="text-clinical-muted text-xs mt-0.5">Update demographics, SMS phone, or Patient Portal PIN.</p>
          </div>
          <button
            onClick={onClose}
            className="p-1 rounded-lg text-clinical-muted hover:text-clinical-text hover:bg-recessed transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {error && (
          <div className="text-clinical-critical text-xs mb-4 p-3 bg-clinical-critical-bg border border-[var(--status-crit-border)] rounded-lg flex items-center gap-2">
            <AlertCircle className="w-4 h-4 flex-shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="label">Full Name *</label>
            <input
              className="input"
              value={form.full_name ?? ''}
              onChange={e => setForm(f => ({ ...f, full_name: e.target.value }))}
              required
            />
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="label">Age (Years)</label>
              <input
                className="input font-mono tabular-nums"
                type="number"
                min={1}
                max={120}
                value={form.age ?? ''}
                onChange={e => setForm(f => ({ ...f, age: e.target.value ? parseInt(e.target.value) : undefined }))}
              />
            </div>

            <div>
              <label className="label">Mobile Phone (SMS)</label>
              <input
                className="input font-mono tabular-nums"
                placeholder="+8801712345678"
                value={form.phone_number ?? ''}
                onChange={e => setForm(f => ({ ...f, phone_number: e.target.value }))}
              />
            </div>
          </div>

          <div>
            <label className="label flex items-center justify-between">
              <span>{patient.has_portal_pin ? 'Reset Portal PIN' : 'Set Portal PIN'}</span>
              <span className={patient.has_portal_pin ? 'badge-green text-[10px] py-0' : 'badge-gray text-[10px] py-0'}>
                {patient.has_portal_pin ? 'PIN Active' : 'No PIN Set'}
              </span>
            </label>
            <input
              className="input font-mono tabular-nums"
              type="password"
              minLength={4}
              maxLength={32}
              placeholder={patient.has_portal_pin ? 'Leave blank to keep existing PIN' : 'Enter 4–8 character PIN'}
              value={form.portal_pin ?? ''}
              onChange={e => setForm(f => ({ ...f, portal_pin: e.target.value }))}
            />
          </div>

          <div>
            <label className="label">Notes</label>
            <textarea
              className="input h-16 resize-none"
              value={form.notes ?? ''}
              onChange={e => setForm(f => ({ ...f, notes: e.target.value }))}
            />
          </div>

          <label className="flex items-center gap-2 text-xs text-clinical-text cursor-pointer">
            <input
              type="checkbox"
              checked={Boolean(form.is_archived)}
              onChange={e => setForm(f => ({ ...f, is_archived: e.target.checked }))}
            />
            Archive patient record (disables Patient Portal sign-in)
          </label>

          <div className="flex gap-3 pt-3 border-t border-clinical-border">
            <button type="button" className="btn-secondary flex-1" onClick={onClose}>
              Cancel
            </button>
            <button
              type="submit"
              className="btn-primary flex-1"
              disabled={mutation.isPending || !form.full_name?.trim()}
            >
              {mutation.isPending ? 'Saving…' : 'Save Changes'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

export default function PatientsPage() {
  const navigate = useNavigate();
  const [search, setSearch] = useState('');
  const [showArchived, setShowArchived] = useState(false);
  const [showAdd, setShowAdd] = useState(false);
  const [editingPatient, setEditingPatient] = useState<Patient | null>(null);

  const { data, isLoading, error } = useQuery({
    queryKey: ['patients', search, showArchived],
    queryFn: () => api.getPatients({ search: search || undefined, archived: showArchived || undefined }),
    refetchInterval: 45_000,
    staleTime: 15_000,
  });

  return (
    <div className="space-y-6">
      {/* Header Bar */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-3 border-b border-clinical-border">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-clinical-text flex items-center gap-2">
            <Users className="w-5 h-5 text-clinical-muted" />
            Patient Registry &amp; Live Vitals
          </h1>
          <p className="text-clinical-muted text-xs mt-0.5 tabular-nums">
            {data?.total ?? 0} registered patient{data?.total !== 1 ? 's' : ''} · latest vitals snapshot &amp; Patient Portal PIN access
          </p>
        </div>

        <button
          className="btn-primary text-xs self-start sm:self-auto"
          onClick={() => setShowAdd(true)}
        >
          <Plus className="w-4 h-4" />
          Register Patient
        </button>
      </div>

      {/* Search and Filters */}
      <div className="flex flex-col sm:flex-row gap-3">
        <div className="relative flex-1">
          <Search className="w-4 h-4 text-clinical-muted absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            className="input pl-9 text-xs"
            placeholder="Search by patient ID code or full name…"
            value={search}
            onChange={e => setSearch(e.target.value)}
          />
        </div>
        <button
          className={`btn-secondary text-xs flex items-center gap-2 self-start sm:self-auto ${
            showArchived ? 'bg-clinical-accent-soft text-clinical-accent border-clinical-accent-border' : ''
          }`}
          onClick={() => setShowArchived(v => !v)}
        >
          <Archive className="w-3.5 h-3.5" />
          {showArchived ? 'Hide Archived' : 'Include Archived'}
        </button>
      </div>

      {/* Patient Table Card */}
      <div className="card p-0 overflow-hidden">
        {isLoading ? (
          <div className="text-clinical-muted text-xs text-center py-12 flex items-center justify-center gap-2">
            <Users className="w-4 h-4 text-clinical-accent" />
            Loading patient records…
          </div>
        ) : error ? (
          <div className="text-clinical-critical text-xs text-center py-12">
            Failed to load patient records from backend.
          </div>
        ) : !data?.items?.length ? (
          <div className="text-center py-16 px-4">
            <div className="w-12 h-12 rounded-full bg-recessed border border-clinical-border flex items-center justify-center mx-auto mb-3">
              <User className="w-6 h-6 text-clinical-muted" />
            </div>
            <div className="text-clinical-text font-medium text-sm">
              {search ? 'No patients match your search filter.' : 'No patients enrolled in this rural clinic yet.'}
            </div>
            <p className="text-clinical-muted text-xs mt-1 max-w-sm mx-auto">
              {search ? 'Try searching by patient ID (e.g. P001) or part of their name.' : 'Register the first patient to begin ingesting ECG and vitals telemetry.'}
            </p>
            {!search && (
              <button className="btn-primary text-xs mt-4" onClick={() => setShowAdd(true)}>
                <Plus className="w-3.5 h-3.5" />
                Enroll First Patient
              </button>
            )}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-clinical-border text-clinical-muted text-left bg-recessed">
                  <th className="px-5 py-3 font-semibold uppercase tracking-wider">Patient</th>
                  <th className="px-5 py-3 font-semibold uppercase tracking-wider">Latest Vitals Snapshot</th>
                  <th className="px-5 py-3 font-semibold uppercase tracking-wider hidden lg:table-cell">Last Recorded (Local)</th>
                  <th className="px-5 py-3 font-semibold uppercase tracking-wider hidden md:table-cell">Node &amp; Phone</th>
                  <th className="px-5 py-3 font-semibold uppercase tracking-wider hidden sm:table-cell">Portal Access</th>
                  <th className="px-5 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-clinical-border">
                {data.items.map(p => {
                  const lv = p.latest_vital;
                  const lastTs = lv ? formatLocalDateTime(lv.recorded_at || lv.created_at) : null;
                  return (
                    <tr
                      key={p.id}
                      className="table-row cursor-pointer group"
                      onClick={() => navigate(`/patients/${p.patient_id}`)}
                    >
                      <td className="px-5 py-3.5">
                        <div className="flex items-center gap-2">
                          <span className="font-mono tabular-nums font-semibold text-clinical-accent">
                            {p.patient_id}
                          </span>
                          {p.is_archived && <span className="badge-gray text-[10px] py-0">Archived</span>}
                        </div>
                        <div className="font-medium text-clinical-text mt-0.5">
                          {p.full_name}
                          {p.age ? <span className="text-clinical-muted font-normal ml-1.5">· {p.age} yrs</span> : null}
                        </div>
                      </td>

                      <td className="px-5 py-3.5">
                        {lv ? (
                          <div className="flex flex-wrap items-center gap-2.5 font-mono tabular-nums text-clinical-text">
                            <span className="inline-flex items-center gap-1">
                              <Heart className="w-3 h-3 text-clinical-muted" />
                              {lv.heart_rate_bpm != null ? `${lv.heart_rate_bpm.toFixed(0)} BPM` : '—'}
                            </span>
                            <span className="inline-flex items-center gap-1">
                              <Droplets className="w-3 h-3 text-clinical-muted" />
                              {lv.spo2_percent != null ? `${lv.spo2_percent.toFixed(1)}%` : '—'}
                            </span>
                            <span className="inline-flex items-center gap-1">
                              <Thermometer className="w-3 h-3 text-clinical-muted" />
                              {lv.temperature_c != null ? `${lv.temperature_c.toFixed(2)} °C` : '—'}
                            </span>
                          </div>
                        ) : (
                          <span className="text-clinical-muted italic">No vitals received</span>
                        )}
                      </td>

                      <td className="px-5 py-3.5 text-clinical-muted text-[11px] font-mono tabular-nums hidden lg:table-cell">
                        {lastTs ? (
                          <span className="inline-flex items-center gap-1">
                            <Clock className="w-3 h-3" />
                            {lastTs}
                          </span>
                        ) : (
                          '—'
                        )}
                      </td>

                      <td className="px-5 py-3.5 hidden md:table-cell">
                        <div className="inline-flex items-center gap-1.5 font-mono text-[11px] bg-recessed px-2 py-0.5 rounded border border-clinical-border text-clinical-text">
                          <Radio className="w-3 h-3 text-clinical-success" />
                          {p.device?.device_id || 'Unassigned'}
                        </div>
                        <div className="text-[11px] font-mono tabular-nums text-clinical-muted mt-1">
                          {p.phone_number || 'No SMS phone'}
                        </div>
                      </td>

                      <td className="px-5 py-3.5 hidden sm:table-cell">
                        <span className={p.has_portal_pin ? 'badge-green text-[10px]' : 'badge-gray text-[10px]'}>
                          <KeyRound className="w-3 h-3" />
                          {p.has_portal_pin ? 'PIN Set' : 'No PIN'}
                        </span>
                      </td>

                      <td className="px-5 py-3.5 text-right">
                        <div className="inline-flex items-center gap-2">
                          <button
                            type="button"
                            onClick={e => {
                              e.stopPropagation();
                              setEditingPatient(p);
                            }}
                            className="btn-secondary text-[11px] py-1 px-2"
                            title="Edit patient or set Portal PIN"
                          >
                            <Edit3 className="w-3 h-3" />
                            Edit / PIN
                          </button>
                          <span className="inline-flex items-center gap-1 text-clinical-muted group-hover:text-clinical-accent font-medium">
                            Chart
                            <ChevronRight className="w-3.5 h-3.5" />
                          </span>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {showAdd && <AddPatientModal onClose={() => setShowAdd(false)} />}
      {editingPatient && (
        <EditPatientModal patient={editingPatient} onClose={() => setEditingPatient(null)} />
      )}
    </div>
  );
}
