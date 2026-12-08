import { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useParams, useNavigate, Link } from 'react-router-dom';
import {
  ArrowLeft, Heart, Thermometer, Activity, FileText, Edit3, Save, X,
  AlertCircle, ChevronRight, Clock, Brain, Radio, Plus,
  MessageSquare, Phone, Send, CheckCheck, ArrowDownLeft, ArrowUpRight, KeyRound, Droplets
} from 'lucide-react';
import { api } from '../services/api';
import type { PatientUpdate } from '../types';
import { formatDistanceToNow } from 'date-fns';
import ECGSessionStrip from '../components/ECGSessionStrip';
import { formatLocalDateTime } from '../utils/dateTime';

type DetailTab = 'overview' | 'history' | 'ecg' | 'prescriptions' | 'messages';

function VitalCard({
  label,
  value,
  unit,
  icon: Icon,
  timestamp,
  isStale,
}: {
  label: string;
  value: number | null | undefined;
  unit: string;
  icon: React.ElementType;
  timestamp?: string | null;
  isStale?: boolean;
}) {
  const isZeroHR = label === 'Heart Rate' && value === 0;
  const isHypoxia = label === 'SpO₂' && value != null && value < 90;
  const isBradycardia = label === 'Heart Rate' && value != null && value > 0 && value < 60;
  const isTachycardia = label === 'Heart Rate' && value != null && value > 100;
  const isFever = label === 'Temperature' && value != null && value > 37.8;

  const isCritical = isZeroHR || isHypoxia;
  const isWarning = isBradycardia || isTachycardia || isFever;

  return (
    <div
      className={`stat-card p-4 ${
        isCritical
          ? 'border-[var(--status-crit-border)]'
          : isWarning
          ? 'border-[var(--status-warn-border)]'
          : ''
      }`}
    >
      <div className="flex items-center justify-between">
        <span className="text-clinical-muted text-xs font-semibold uppercase tracking-wider">{label}</span>
        <div className="w-7 h-7 rounded-lg bg-recessed border border-clinical-border flex items-center justify-center text-clinical-muted">
          <Icon className="w-4 h-4" />
        </div>
      </div>

      <div className="my-2">
        <div
          className={`text-2xl font-semibold font-mono tabular-nums tracking-tight ${
            value != null
              ? isCritical
                ? 'text-clinical-critical'
                : isWarning
                ? 'text-clinical-warning'
                : 'text-clinical-text'
              : 'text-clinical-muted'
          }`}
        >
          {value != null ? (label === 'Temperature' ? value.toFixed(2) : value.toFixed(label === 'SpO₂' ? 1 : 0)) : '—'}
          {value != null && <span className="text-xs font-normal text-clinical-muted ml-1">{unit}</span>}
        </div>

        <div className="text-[11px] text-clinical-muted font-mono tabular-nums mt-1 flex items-center gap-1">
          <Clock className="w-3 h-3 flex-shrink-0" />
          {timestamp ? formatLocalDateTime(timestamp) : 'No reading yet'}
        </div>

        {isZeroHR && (
          <div className="text-[11px] text-clinical-critical font-semibold mt-1 flex items-center gap-1">
            <AlertCircle className="w-3.5 h-3.5" /> Critical: No Pulse Detected
          </div>
        )}
        {isHypoxia && (
          <div className="text-[11px] text-clinical-critical font-semibold mt-1 flex items-center gap-1">
            <AlertCircle className="w-3.5 h-3.5" /> Hypoxemia (&lt;90% SpO₂)
          </div>
        )}
        {isBradycardia && (
          <div className="text-[11px] text-clinical-warning font-medium mt-1">Bradycardia (&lt;60 BPM)</div>
        )}
        {isTachycardia && (
          <div className="text-[11px] text-clinical-warning font-medium mt-1">Tachycardia (&gt;100 BPM)</div>
        )}
        {isFever && (
          <div className="text-[11px] text-clinical-warning font-medium mt-1">Elevated Temperature (&gt;37.8°C)</div>
        )}
        {isStale && (
          <div className="text-[10px] text-clinical-warning font-mono tabular-nums mt-1">Telemetry Stale (&gt;60m)</div>
        )}
      </div>
    </div>
  );
}

function AIBadge({
  status,
  classification,
  confidence,
}: {
  status: string;
  classification: string | null;
  confidence: number | null;
}) {
  if (status === 'pending') return <span className="badge-gray"><Brain className="w-3 h-3" />AI Pending</span>;
  if (status === 'processing') return <span className="badge-blue"><Brain className="w-3 h-3" />AI Processing</span>;
  if (status === 'failed') return <span className="badge-red"><Brain className="w-3 h-3" />AI Failed</span>;
  if (classification) {
    const isNormal = classification.toLowerCase().includes('normal') || classification.toLowerCase().includes('sinus');
    return (
      <span className={isNormal ? 'badge-green tabular-nums' : 'badge-yellow tabular-nums'}>
        <Brain className="w-3 h-3" />
        {classification}{confidence ? ` (${(confidence * 100).toFixed(0)}%)` : ''}
      </span>
    );
  }
  return <span className="badge-gray"><Brain className="w-3 h-3" />No analysis</span>;
}

export default function PatientDetailPage() {
  const { patientId } = useParams<{ patientId: string }>();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [activeTab, setActiveTab] = useState<DetailTab>('overview');
  const [editing, setEditing] = useState(false);
  const [editForm, setEditForm] = useState<PatientUpdate>({});
  const [noteText, setNoteText] = useState('');
  const [savingNote, setSavingNote] = useState(false);
  const [smsDraft, setSmsDraft] = useState('');
  const [smsError, setSmsError] = useState('');
  const [smsIdempKey, setSmsIdempKey] = useState(() =>
    typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
      ? `pat-${crypto.randomUUID()}`
      : `pat-${Date.now()}`
  );

  const { data: patient, isLoading: patLoading, error: patError } = useQuery({
    queryKey: ['patient', patientId],
    queryFn: () => api.getPatient(patientId!),
    enabled: !!patientId,
  });

  const { data: vitals = [] } = useQuery({
    queryKey: ['patient-vitals', patientId],
    queryFn: () => api.getPatientVitals(patientId!, 100),
    enabled: !!patientId,
    refetchInterval: 15_000,
  });

  const { data: ecgList = [] } = useQuery({
    queryKey: ['patient-ecg', patientId],
    queryFn: () => api.getPatientECGRecordings(patientId!),
    enabled: !!patientId,
    refetchInterval: 15_000,
  });

  const { data: notes, refetch: refetchNotes } = useQuery({
    queryKey: ['patient-notes', patientId],
    queryFn: () => api.getPatientNotes(patientId!),
    enabled: !!patientId,
  });

  const { data: prescriptions = [] } = useQuery({
    queryKey: ['patient-prescriptions', patientId],
    queryFn: () => api.getPatientPrescriptions(patientId!),
    enabled: !!patientId,
    refetchInterval: 10_000,
  });

  const { data: smsHistory } = useQuery({
    queryKey: ['patient-messages', patientId],
    queryFn: () => api.getPatientMessages(patientId!, { order: 'desc', size: 50 }),
    enabled: !!patientId,
    refetchInterval: 8_000,
  });

  const sendSmsMutation = useMutation({
    mutationFn: () =>
      api.sendPatientMessage(patientId!, {
        body: smsDraft.trim(),
        idempotency_key: smsIdempKey,
      }),
    onSuccess: () => {
      setSmsDraft('');
      setSmsError('');
      setSmsIdempKey(
        typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
          ? `pat-${crypto.randomUUID()}`
          : `pat-${Date.now()}`
      );
      qc.invalidateQueries({ queryKey: ['patient-messages', patientId] });
      qc.invalidateQueries({ queryKey: ['conversations'] });
      qc.invalidateQueries({ queryKey: ['unread-messages-count'] });
    },
    onError: (e: any) => {
      setSmsError(e.response?.data?.detail || e.message || 'Failed to queue SMS');
    },
  });

  const reviewSmsMutation = useMutation({
    mutationFn: (messageUid: string) => api.reviewMessage(messageUid),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['patient-messages', patientId] });
      qc.invalidateQueries({ queryKey: ['conversations'] });
      qc.invalidateQueries({ queryKey: ['unread-messages-count'] });
    },
  });

  const updateMutation = useMutation({
    mutationFn: (data: PatientUpdate) => api.updatePatient(patientId!, data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['patient', patientId] });
      qc.invalidateQueries({ queryKey: ['patients'] });
      setEditing(false);
    },
  });

  const latestHR = vitals.find(v => v.heart_rate_bpm !== null);
  const latestSpO2 = vitals.find(v => v.spo2_percent !== null && v.spo2_percent > 0);
  const latestTemp = vitals.find(v => v.temperature_c !== null && v.temperature_c > -50);
  const latestAny = vitals[0];

  const handleSaveNote = async () => {
    if (!noteText.trim() || !patientId) return;
    setSavingNote(true);
    try {
      await api.addPatientNote(patientId, noteText.trim());
      setNoteText('');
      refetchNotes();
    } finally {
      setSavingNote(false);
    }
  };

  if (patLoading) {
    return (
      <div className="flex items-center justify-center min-h-[400px]">
        <div className="text-clinical-muted flex items-center gap-2 text-sm font-medium">
          <Activity className="w-4 h-4 text-clinical-accent" />
          Loading patient clinical chart…
        </div>
      </div>
    );
  }

  if (patError || !patient) {
    return (
      <div className="card border-[var(--status-crit-border)] bg-clinical-critical-bg p-4 text-clinical-critical flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <AlertCircle className="w-5 h-5" />
          <span>Patient record not found or inaccessible.</span>
        </div>
        <button className="btn-secondary text-xs" onClick={() => navigate('/patients')}>
          Back to Patient List
        </button>
      </div>
    );
  }

  const isStale = latestAny
    ? Date.now() - new Date(latestAny.recorded_at || latestAny.created_at).getTime() > 60 * 60 * 1000
    : false;

  const smsItems = smsHistory?.items ?? [];

  return (
    <div className="space-y-6 max-w-6xl">
      {/* Patient Profile Hero Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 pb-4 border-b border-clinical-border">
        <div className="flex items-start gap-3">
          <button
            onClick={() => navigate('/patients')}
            className="btn-secondary p-2 mt-0.5"
            title="Return to Patients"
          >
            <ArrowLeft className="w-4 h-4" />
          </button>
          <div>
            <div className="flex items-center gap-2.5 flex-wrap">
              <h1 className="text-xl font-bold text-clinical-text">{patient.full_name}</h1>
              <span className="font-mono tabular-nums text-xs px-2 py-0.5 rounded bg-recessed text-clinical-accent border border-clinical-border">
                {patient.patient_id}
              </span>
              {patient.is_archived ? (
                <span className="badge-gray">Archived</span>
              ) : (
                <span className="badge-green">
                  <span className="w-1.5 h-1.5 rounded-full bg-current" />
                  Active Telemetry
                </span>
              )}
              <span className={patient.has_portal_pin ? 'badge-green text-[10px]' : 'badge-gray text-[10px]'}>
                <KeyRound className="w-3 h-3" />
                {patient.has_portal_pin ? 'Portal PIN Set' : 'No Portal PIN'}
              </span>
            </div>
            <p className="text-clinical-muted text-xs mt-1 flex items-center gap-2 flex-wrap tabular-nums">
              <span>{patient.age ? `${patient.age} years old` : 'Age Unspecified'}</span>
              <span>·</span>
              <span className="inline-flex items-center gap-1 font-mono text-clinical-text">
                <Phone className="w-3 h-3 text-clinical-muted" />
                {patient.phone_number || 'Phone Unregistered'}
                {patient.phone_number && (
                  <span className={`font-sans text-[10px] py-0 ${patient.phone_verified ? 'badge-green' : 'badge-yellow'}`}>
                    {patient.phone_verified ? 'Verified' : 'Unverified'}
                  </span>
                )}
              </span>
              <span>·</span>
              <span>Enrolled {formatLocalDateTime(patient.created_at)}</span>
              <span>·</span>
              <span className="flex items-center gap-1 font-mono text-clinical-accent">
                <Radio className="w-3 h-3 text-clinical-success" />
                {patient.device?.device_id || 'Unlinked'}
              </span>
            </p>
          </div>
        </div>

        {/* Action Controls */}
        <div className="flex items-center gap-2 self-start md:self-auto flex-wrap">
          {!editing ? (
            <>
              <button
                className="btn-secondary text-xs"
                onClick={() => {
                  setEditing(true);
                  setEditForm({
                    full_name: patient.full_name,
                    age: patient.age ?? undefined,
                    phone_number: patient.phone_number ?? undefined,
                    notes: patient.notes ?? undefined,
                    portal_pin: '',
                  });
                }}
              >
                <Edit3 className="w-3.5 h-3.5" />
                Edit Profile / PIN
              </button>
              <Link to={`/messages?patient=${patient.patient_id}`} className="btn-secondary text-xs">
                <MessageSquare className="w-3.5 h-3.5 text-clinical-muted" />
                SMS Hub
              </Link>
              <Link to="/prescriptions" className="btn-primary text-xs">
                <Plus className="w-3.5 h-3.5" />
                Issue Prescription
              </Link>
            </>
          ) : (
            <>
              <button
                className="btn-primary text-xs"
                onClick={() => {
                  const payload: PatientUpdate = {
                    full_name: editForm.full_name,
                    age: editForm.age,
                    phone_number: editForm.phone_number || null,
                    notes: editForm.notes,
                  };
                  if (editForm.portal_pin && editForm.portal_pin.trim()) {
                    payload.portal_pin = editForm.portal_pin.trim();
                  }
                  updateMutation.mutate(payload);
                }}
                disabled={updateMutation.isPending}
              >
                <Save className="w-3.5 h-3.5" />
                {updateMutation.isPending ? 'Saving…' : 'Save Changes'}
              </button>
              <button className="btn-secondary text-xs" onClick={() => setEditing(false)}>
                <X className="w-3.5 h-3.5" />
                Cancel
              </button>
            </>
          )}
        </div>
      </div>

      {/* Profile Edit Drawer (Conditional) */}
      {editing && (
        <div className="card space-y-4">
          <h2 className="text-sm font-semibold text-clinical-text flex items-center gap-2">
            <Edit3 className="w-4 h-4 text-clinical-accent" />
            Edit Demographic, SMS Phone &amp; Portal PIN
          </h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <div>
              <label className="label">Full Name</label>
              <input
                className="input"
                value={editForm.full_name ?? ''}
                onChange={e => setEditForm(f => ({ ...f, full_name: e.target.value }))}
              />
            </div>
            <div>
              <label className="label">Age</label>
              <input
                className="input font-mono tabular-nums"
                type="number"
                value={editForm.age ?? ''}
                onChange={e => setEditForm(f => ({ ...f, age: e.target.value ? parseInt(e.target.value) : undefined }))}
              />
            </div>
            <div>
              <label className="label">Registered Phone (SMS)</label>
              <input
                className="input font-mono tabular-nums"
                placeholder="+8801712345678"
                value={editForm.phone_number ?? ''}
                onChange={e => setEditForm(f => ({ ...f, phone_number: e.target.value || null }))}
              />
            </div>
            <div>
              <label className="label">Portal PIN (4–32 chars)</label>
              <input
                className="input font-mono tabular-nums"
                type="password"
                placeholder={patient.has_portal_pin ? 'Leave blank to keep' : 'Set Portal PIN'}
                value={editForm.portal_pin ?? ''}
                onChange={e => setEditForm(f => ({ ...f, portal_pin: e.target.value }))}
              />
            </div>
          </div>
          <div>
            <label className="label">Clinical Intake Notes</label>
            <textarea
              className="input h-20 resize-none"
              value={editForm.notes ?? ''}
              onChange={e => setEditForm(f => ({ ...f, notes: e.target.value || undefined }))}
            />
          </div>
        </div>
      )}

      {/* Latest Telemetry Cards (Always Visible Above Tabs) */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <VitalCard
          label="Heart Rate"
          value={latestHR?.heart_rate_bpm}
          unit="BPM"
          icon={Heart}
          timestamp={latestHR ? (latestHR.recorded_at || latestHR.created_at) : null}
          isStale={isStale}
        />
        <VitalCard
          label="SpO₂"
          value={latestSpO2?.spo2_percent}
          unit="%"
          icon={Droplets}
          timestamp={latestSpO2 ? (latestSpO2.recorded_at || latestSpO2.created_at) : null}
          isStale={isStale}
        />
        <VitalCard
          label="Temperature"
          value={latestTemp?.temperature_c}
          unit="°C"
          icon={Thermometer}
          timestamp={latestTemp ? (latestTemp.recorded_at || latestTemp.created_at) : null}
          isStale={isStale}
        />
      </div>

      {/* Unified Patient Chart Tabs */}
      <div className="flex items-center gap-2 border-b border-clinical-border overflow-x-auto">
        {(
          [
            { id: 'overview', label: 'ECG & Overview', icon: Activity },
            { id: 'history', label: `Vitals History (${vitals.length})`, icon: Heart },
            { id: 'ecg', label: `ECG Sessions (${ecgList.length})`, icon: Activity },
            { id: 'prescriptions', label: `Prescriptions (${prescriptions.length})`, icon: FileText },
            { id: 'messages', label: `Messages (${smsItems.length})`, icon: MessageSquare },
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

      {/* Tab 1: Overview (Inline Calibrated ECG + Notes) */}
      {activeTab === 'overview' && (
        <div className="space-y-6">
          <ECGSessionStrip sessions={ecgList} title="Patient ECG Waveform" compactHeight={320} />

          <div className="card space-y-4">
            <h2 className="text-sm font-semibold text-clinical-text flex items-center gap-2">
              <FileText className="w-4 h-4 text-clinical-muted" />
              Physician Clinical Notes
            </h2>
            <div className="space-y-2.5">
              {!notes?.length ? (
                <div className="text-clinical-muted text-xs py-3 text-center">No clinical observations logged yet.</div>
              ) : (
                notes.map(note => (
                  <div key={note.id} className="p-3 bg-recessed rounded-lg border border-clinical-border">
                    <div className="text-clinical-text text-xs whitespace-pre-wrap leading-relaxed">{note.content}</div>
                    <div className="text-clinical-muted text-[10px] mt-2 font-mono tabular-nums flex items-center gap-1.5">
                      <Clock className="w-3 h-3" />
                      {formatLocalDateTime(note.created_at)} ({formatDistanceToNow(new Date(note.created_at), { addSuffix: true })})
                    </div>
                  </div>
                ))
              )}
            </div>
            <div className="space-y-2.5 pt-2 border-t border-clinical-border">
              <textarea
                className="input h-20 resize-none text-xs"
                placeholder="Record clinical observations, dosage adjustments, or telephone consult notes…"
                value={noteText}
                onChange={e => setNoteText(e.target.value)}
              />
              <div className="flex justify-end">
                <button
                  className="btn-primary text-xs"
                  onClick={handleSaveNote}
                  disabled={savingNote || !noteText.trim()}
                >
                  {savingNote ? 'Recording Note…' : 'Add Clinical Note'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Tab 2: Full Vitals History Table */}
      {activeTab === 'history' && (
        <div className="card p-0 overflow-hidden">
          <div className="p-4 border-b border-clinical-border bg-recessed flex items-center justify-between">
            <span className="text-sm font-semibold text-clinical-text">All Recorded Vitals</span>
            <Link to="/vitals" className="text-xs text-clinical-accent hover:underline font-medium flex items-center gap-1">
              Cross-Patient Vitals View <ChevronRight className="w-3 h-3" />
            </Link>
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
                    <th className="px-5 py-3 font-semibold uppercase tracking-wider">Batch ID</th>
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
                      <td className="px-5 py-3 font-mono text-[11px] text-clinical-muted">{v.batch_id}</td>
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

      {/* Tab 3: ECG Sessions */}
      {activeTab === 'ecg' && (
        <div className="space-y-4">
          <ECGSessionStrip sessions={ecgList} title="Interactive ECG Strip Viewer" compactHeight={340} />
          <div className="card space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-clinical-text flex items-center gap-2">
                <Activity className="w-4 h-4 text-clinical-muted" />
                Recorded ECG Sessions
              </h2>
              <Link to="/recordings" className="text-xs text-clinical-accent hover:underline font-medium flex items-center gap-1">
                All Clinic Sessions <ChevronRight className="w-3 h-3" />
              </Link>
            </div>
            {!ecgList.length ? (
              <div className="text-clinical-muted text-xs py-6 text-center">No ECG sessions recorded yet.</div>
            ) : (
              <div className="space-y-2">
                {ecgList.map(ecg => {
                  const recId = ecg.recording_id || ecg.session_id || `${ecg.id}`;
                  const recordedAt = ecg.recorded_at || ecg.started_at || ecg.created_at;
                  const sampleCount = ecg.sample_count ?? ecg.total_samples ?? 0;
                  return (
                    <Link
                      key={ecg.id}
                      to={`/ecg/${recId}`}
                      className="flex items-center justify-between p-3 rounded-lg bg-recessed border border-clinical-border hover:border-clinical-border-strong transition-colors group"
                    >
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="font-mono tabular-nums text-xs font-semibold text-clinical-accent">
                            {recId}
                          </span>
                          <AIBadge
                            status={ecg.ai_analysis_status}
                            classification={ecg.ai_classification ?? null}
                            confidence={ecg.ai_confidence ?? null}
                          />
                          {(ecg.lead_off || (ecg.lead_off_count ?? 0) > 0) && (
                            <span className="badge-red text-[10px]">Lead Off</span>
                          )}
                        </div>
                        <div className="text-clinical-muted text-[11px] mt-1 font-mono tabular-nums">
                          {formatLocalDateTime(recordedAt)} · {sampleCount} samples @ {ecg.sampling_rate_hz} Hz
                        </div>
                      </div>
                      <ChevronRight className="w-4 h-4 text-clinical-muted group-hover:text-clinical-accent flex-shrink-0" />
                    </Link>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Tab 4: Prescriptions */}
      {activeTab === 'prescriptions' && (
        <div className="card space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-clinical-text flex items-center gap-2">
              <FileText className="w-4 h-4 text-clinical-muted" />
              Patient Directives &amp; Prescriptions
            </h2>
            <Link to="/prescriptions" className="btn-primary text-xs">
              <Plus className="w-3.5 h-3.5" />
              Issue Prescription
            </Link>
          </div>
          {!prescriptions.length ? (
            <div className="text-clinical-muted text-xs py-8 text-center">
              No clinical directives dispatched to this patient yet.
            </div>
          ) : (
            <div className="space-y-2.5">
              {prescriptions.map(p => (
                <div
                  key={p.id}
                  className="p-3.5 bg-recessed rounded-lg border border-clinical-border flex flex-col sm:flex-row sm:items-center justify-between gap-3"
                >
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="font-semibold text-xs text-clinical-text">{p.medication}</span>
                      <span className="text-clinical-muted text-xs">
                        ({p.dosage} · {p.frequency} · {p.duration})
                      </span>
                      <span
                        className={`text-[10px] ${
                          p.status === 'Acknowledged'
                            ? 'badge-green'
                            : p.status === 'Delivered'
                            ? 'badge-blue'
                            : 'badge-yellow'
                        }`}
                      >
                        {p.status}
                      </span>
                    </div>
                    <div className="text-[11px] text-clinical-muted">
                      Dx: {p.assessment} {p.instructions ? `— ${p.instructions}` : ''}
                    </div>
                  </div>
                  <div className="text-[11px] text-clinical-muted font-mono tabular-nums flex-shrink-0">
                    {formatLocalDateTime(p.created_at)}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Tab 5: SMS Messages */}
      {activeTab === 'messages' && (
        <div className="card space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
            <div className="flex items-center gap-2 flex-wrap">
              <h2 className="text-sm font-semibold text-clinical-text flex items-center gap-2">
                <MessageSquare className="w-4 h-4 text-clinical-muted" />
                Patient SMS Communication (SIM800L)
              </h2>
              {(smsHistory?.unread_count ?? 0) > 0 && (
                <span className="badge-yellow text-[10px] tabular-nums">
                  {smsHistory?.unread_count} Unread Incoming
                </span>
              )}
            </div>
            <Link
              to={`/messages?patient=${patient.patient_id}`}
              className="text-xs text-clinical-accent hover:underline font-medium flex items-center gap-1"
            >
              Open Full Communication Hub <ChevronRight className="w-3 h-3" />
            </Link>
          </div>

          {!smsItems.length ? (
            <div className="text-clinical-muted text-xs py-4 text-center">
              No SMS messages exchanged with {patient.full_name} yet.
            </div>
          ) : (
            <div className="space-y-2 max-h-96 overflow-y-auto pr-1">
              {smsItems.map(m => (
                <div
                  key={m.message_uid}
                  className={`p-3 rounded-lg border text-xs flex items-start justify-between gap-3 ${
                    m.direction === 'INCOMING' && m.status === 'RECEIVED'
                      ? 'bg-clinical-warning-bg border-[var(--status-warn-border)]'
                      : 'bg-recessed border-clinical-border'
                  }`}
                >
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      {m.direction === 'INCOMING' ? (
                        <span className="inline-flex items-center gap-1 text-clinical-success font-semibold">
                          <ArrowDownLeft className="w-3 h-3" />
                          From <span className="font-mono tabular-nums">{m.sender_phone}</span>
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 text-clinical-accent font-semibold">
                          <ArrowUpRight className="w-3 h-3" />
                          To <span className="font-mono tabular-nums">{m.recipient_phone}</span>
                        </span>
                      )}
                      <span className="badge-gray font-mono text-[10px] py-0">{m.status}</span>
                      <span className="text-[10px] text-clinical-muted font-mono tabular-nums">
                        {formatLocalDateTime(m.received_at || m.created_at)}
                      </span>
                    </div>
                    <div className="text-clinical-text whitespace-pre-wrap">{m.body}</div>
                    {m.direction === 'INCOMING' && m.caller_id_advisory && (
                      <div className="text-[10px] text-clinical-muted">{m.caller_id_advisory}</div>
                    )}
                  </div>
                  {m.direction === 'INCOMING' && m.status === 'RECEIVED' && (
                    <button
                      type="button"
                      onClick={() => reviewSmsMutation.mutate(m.message_uid)}
                      className="btn-secondary text-[11px] py-1 px-2 text-clinical-success border-[var(--status-success-border)] flex-shrink-0"
                    >
                      <CheckCheck className="w-3 h-3" />
                      Reviewed
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}

          <div className="pt-2 border-t border-clinical-border space-y-2">
            {smsError && (
              <div className="text-xs text-clinical-critical bg-clinical-critical-bg border border-[var(--status-crit-border)] rounded-lg p-2">
                {smsError}
              </div>
            )}
            <div className="flex gap-2">
              <input
                className="input text-xs flex-1"
                placeholder={
                  patient.phone_number
                    ? `Send quick SMS to ${patient.phone_number} via ESP32 SIM800L…`
                    : 'Register patient phone number in Edit Profile to send SMS…'
                }
                value={smsDraft}
                onChange={e => {
                  setSmsDraft(e.target.value);
                  setSmsIdempKey(
                    typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
                      ? `pat-${crypto.randomUUID()}`
                      : `pat-${Date.now()}`
                  );
                }}
              />
              <button
                type="button"
                className="btn-primary text-xs px-4"
                disabled={!smsDraft.trim() || !patient.phone_number || sendSmsMutation.isPending}
                onClick={() => sendSmsMutation.mutate()}
              >
                <Send className="w-3.5 h-3.5" />
                {sendSmsMutation.isPending ? 'Queuing…' : 'Send SMS'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
