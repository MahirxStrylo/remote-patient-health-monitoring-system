import { useState, useMemo, useEffect } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  FileText, Plus, Search, CheckCircle, Clock, AlertCircle, X,
  Radio, Send, Monitor, Eye, MessageSquare
} from 'lucide-react';
import { api } from '../services/api';
import type { Prescription, PrescriptionCreate } from '../types';
import { format } from 'date-fns';
import { analyzeSmsComposer, formatPrescriptionSms } from '../utils/sms';

function StatusBadge({ status }: {
  status: Prescription['status'];
  deliveredAt?: string | null;
  acknowledgedAt?: string | null;
}) {
  switch (status) {
    case 'Pending':
      return (
        <span className="badge-yellow">
          <span className="w-1.5 h-1.5 rounded-full bg-current" />
          Pending Delivery
        </span>
      );
    case 'Delivered':
      return (
        <span className="badge-blue">
          <Radio className="w-3 h-3" />
          Delivered to Device
        </span>
      );
    case 'Acknowledged':
      return (
        <span className="badge-green">
          <CheckCircle className="w-3 h-3" />
          Acknowledged
        </span>
      );
    default:
      return (
        <span className="badge-gray">
          <Clock className="w-3 h-3" />
          {status}
        </span>
      );
  }
}

// 20x4 LCD Screen Simulator Component (retained for Wokwi prototype reference)
function LCDScreen({ page, prescription }: { page: number; prescription: Partial<Prescription> }) {
  const pad = (s: string) => s.slice(0, 20).padEnd(20, ' ');
  let l1 = '', l2 = '', l3 = '', l4 = '';

  if (page === 1) {
    l1 = pad(`* DOCTOR ADVICE 1/4 *`);
    l2 = pad(`Pt: ${prescription.patient_code || 'P001'}`);
    l3 = pad(`Rx: ${prescription.assessment || 'Under Review'}`);
    l4 = pad(`[NEXT:btn1 CONF:btn2]`);
  } else if (page === 2) {
    l1 = pad(`* MEDICINE 2/4 *`);
    l2 = pad(`Med: ${prescription.medication || 'None'}`);
    l3 = pad(`Dosage: ${prescription.dosage || 'None'}`);
    l4 = pad(`[NEXT:btn1 CONF:btn2]`);
  } else if (page === 3) {
    l1 = pad(`* SCHEDULE 3/4 *`);
    l2 = pad(`Freq: ${prescription.frequency || 'None'}`);
    l3 = pad(`Dur: ${prescription.duration || 'None'}`);
    l4 = pad(`[NEXT:btn1 CONF:btn2]`);
  } else if (page === 4) {
    l1 = pad(`* DIRECTIVE 4/4 *`);
    l2 = pad(`Ins:${(prescription.instructions || 'Follow regimen').slice(0, 16)}`);
    l3 = pad(`F/U:${prescription.follow_up_date || 'As scheduled'}`);
    l4 = pad(`PRESS CONFIRM TO ACK`);
  }

  return (
    <div className="bg-[#12281b] border-2 border-[#08150d] rounded-lg p-3 font-mono text-[#3df47b] select-none">
      <div className="text-[11px] leading-snug tracking-wider whitespace-pre">{l1}</div>
      <div className="text-[11px] leading-snug tracking-wider whitespace-pre">{l2}</div>
      <div className="text-[11px] leading-snug tracking-wider whitespace-pre">{l3}</div>
      <div className="text-[11px] leading-snug tracking-wider whitespace-pre">{l4}</div>
    </div>
  );
}

function CreatePrescriptionModal({
  onClose,
  onCreated,
}: {
  onClose: () => void;
  onCreated: (rx: Prescription) => void;
}) {
  const qc = useQueryClient();
  const [selectedPatientId, setSelectedPatientId] = useState<string>('');
  const [form, setForm] = useState<PrescriptionCreate>({
    assessment: '',
    medication: '',
    dosage: '',
    frequency: '',
    duration: '',
    instructions: '',
    follow_up_date: '',
  });
  const [sendSms, setSendSms] = useState<boolean>(true);
  const [error, setError] = useState('');
  const [previewPage, setPreviewPage] = useState<number>(1);

  const { data: patientsData } = useQuery({
    queryKey: ['patients-list'],
    queryFn: () => api.getPatients({ size: 100 }),
  });

  const { data: devicesData } = useQuery({
    queryKey: ['devices-list'],
    queryFn: () => api.getDevices(),
  });

  const selectedPatient = useMemo(() => {
    return patientsData?.items.find(p => `${p.id}` === selectedPatientId || p.patient_id === selectedPatientId);
  }, [patientsData, selectedPatientId]);

  const assignedDevice = useMemo(() => {
    if (!selectedPatient || !devicesData) return null;
    return devicesData.find(d => d.patient_id === selectedPatient.id);
  }, [selectedPatient, devicesData]);

  const smsPreview = useMemo(() => formatPrescriptionSms(form), [form]);
  const smsAnalysis = useMemo(() => analyzeSmsComposer(smsPreview), [smsPreview]);

  const mutation = useMutation({
    mutationFn: (data: PrescriptionCreate) => {
      const pid = selectedPatient?.patient_id || selectedPatientId;
      return api.createPrescription(pid, {
        ...data,
        device_id: assignedDevice?.id || null,
        send_sms: sendSms,
      });
    },
    onSuccess: (createdRx) => {
      qc.invalidateQueries({ queryKey: ['prescriptions'] });
      qc.invalidateQueries({ queryKey: ['conversations'] });
      qc.invalidateQueries({ queryKey: ['messages'] });
      onCreated(createdRx);
      onClose();
    },
    onError: (e: any) => {
      setError(e.response?.data?.detail || e.message || 'Failed to dispatch prescription');
    },
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedPatientId) {
      setError('Please select a patient.');
      return;
    }
    setError('');
    mutation.mutate(form);
  };

  return (
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 p-4 overflow-y-auto">
      <div className="card w-full max-w-3xl my-8">
        <div className="flex items-center justify-between pb-4 border-b border-clinical-border">
          <div>
            <h2 className="text-clinical-text font-semibold text-lg flex items-center gap-2">
              <FileText className="w-5 h-5 text-clinical-accent" />
              Issue Doctor-to-Patient Directive
            </h2>
            <p className="text-clinical-muted text-xs mt-0.5">
              Saved to the clinical registry and queued for outbound SIM800L GSM SMS delivery.
            </p>
          </div>
          <button onClick={onClose} className="text-clinical-muted hover:text-clinical-text p-1 rounded hover:bg-recessed">
            <X className="w-5 h-5" />
          </button>
        </div>

        {error && (
          <div className="mt-4 p-3 bg-clinical-critical-bg border border-[var(--status-crit-border)] rounded-lg text-clinical-critical text-xs flex items-center gap-2">
            <AlertCircle className="w-4 h-4 flex-shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="mt-4 space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label className="label">Target Patient *</label>
              <select
                className="input"
                value={selectedPatientId}
                onChange={e => setSelectedPatientId(e.target.value)}
                required
              >
                <option value="">Select registered patient…</option>
                {patientsData?.items.map(p => (
                  <option key={p.id} value={p.patient_id}>
                    {p.patient_id} — {p.full_name}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="label">Connected IoT Device</label>
              <div className="input flex items-center justify-between bg-recessed text-clinical-text">
                <span className="text-xs font-mono truncate">
                  {assignedDevice
                    ? `${assignedDevice.device_id}${assignedDevice.description ? ` (${assignedDevice.description})` : ''}`
                    : selectedPatient
                    ? 'No assigned device (Unlinked)'
                    : 'Select patient first'}
                </span>
                <Radio className={`w-4 h-4 flex-shrink-0 ${assignedDevice ? 'text-clinical-success' : 'text-clinical-muted'}`} />
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label className="label">Clinical Assessment / Diagnosis *</label>
              <input
                className="input"
                placeholder="e.g. Mild Bradycardia / Viral Fever"
                value={form.assessment}
                onChange={e => setForm(f => ({ ...f, assessment: e.target.value }))}
                required
                maxLength={80}
              />
            </div>
            <div>
              <label className="label">Prescribed Medication *</label>
              <input
                className="input"
                placeholder="e.g. Paracetamol 500mg"
                value={form.medication}
                onChange={e => setForm(f => ({ ...f, medication: e.target.value }))}
                required
                maxLength={60}
              />
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <div>
              <label className="label">Dosage *</label>
              <input
                className="input"
                placeholder="e.g. 1 Tablet"
                value={form.dosage}
                onChange={e => setForm(f => ({ ...f, dosage: e.target.value }))}
                required
                maxLength={30}
              />
            </div>
            <div>
              <label className="label">Frequency *</label>
              <input
                className="input"
                placeholder="e.g. 3 times daily (8h)"
                value={form.frequency}
                onChange={e => setForm(f => ({ ...f, frequency: e.target.value }))}
                required
                maxLength={30}
              />
            </div>
            <div>
              <label className="label">Duration *</label>
              <input
                className="input"
                placeholder="e.g. 5 days"
                value={form.duration}
                onChange={e => setForm(f => ({ ...f, duration: e.target.value }))}
                required
                maxLength={30}
              />
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label className="label">Special Instructions (Optional)</label>
              <input
                className="input"
                placeholder="e.g. Take after meal with plenty of water"
                value={form.instructions}
                onChange={e => setForm(f => ({ ...f, instructions: e.target.value }))}
                maxLength={100}
              />
            </div>
            <div>
              <label className="label">Follow-up Date (Optional)</label>
              <input
                className="input font-mono tabular-nums"
                type="date"
                value={form.follow_up_date}
                onChange={e => setForm(f => ({ ...f, follow_up_date: e.target.value }))}
              />
            </div>
          </div>

          {/* SMS Bridge Toggle & Compact Live Preview */}
          <div className="pt-2 space-y-2">
            <label className="flex items-start gap-2.5 cursor-pointer select-none p-2.5 rounded-lg bg-recessed border border-clinical-border hover:border-clinical-border-strong transition-colors">
              <input
                type="checkbox"
                checked={sendSms}
                onChange={e => setSendSms(e.target.checked)}
                className="mt-0.5 rounded border-clinical-border text-clinical-accent"
              />
              <div className="flex-1 min-w-0">
                <span className="text-xs font-semibold text-clinical-text flex items-center gap-1.5">
                  <MessageSquare className="w-3.5 h-3.5 text-clinical-accent" />
                  Send prescription to patient&apos;s phone via SMS (SIM800L)
                </span>
                <span className="block text-[11px] text-clinical-muted mt-0.5">
                  Queues an outbound GSM SMS through the patient&apos;s assigned ESP32 + SIM800L unit. Prescription still saves if SMS cannot be queued.
                </span>
              </div>
            </label>

            {sendSms && (
              <div className="p-2.5 rounded-lg bg-recessed border border-clinical-border space-y-1.5">
                <div className="flex items-center justify-between gap-2 text-[11px]">
                  <span className="font-semibold text-clinical-muted">
                    Outbound SMS Preview
                  </span>
                  {smsPreview && (
                    <span
                      className={`font-mono tabular-nums ${
                        smsAnalysis.encoding === 'UNSUPPORTED' || smsAnalysis.charCount > 1600
                          ? 'text-clinical-critical font-semibold'
                          : 'text-clinical-accent'
                      }`}
                    >
                      {smsAnalysis.charCount} chars · {smsAnalysis.encoding} · {smsAnalysis.segments} segment{smsAnalysis.segments === 1 ? '' : 's'}
                    </span>
                  )}
                </div>
                <div className="text-xs font-mono text-clinical-text bg-surface px-2.5 py-2 rounded border border-clinical-border break-words">
                  {smsPreview || (
                    <span className="text-clinical-muted italic">
                      Enter medication and regimen fields above to preview the SMS…
                    </span>
                  )}
                </div>
                {smsAnalysis.encoding === 'UNSUPPORTED' && (
                  <p className="text-[11px] text-clinical-critical">
                    Contains non-BMP character ({smsAnalysis.unsupportedChar}) unsupported by SIM800L UCS-2; prescription will save without SMS.
                  </p>
                )}
                {selectedPatient && (!selectedPatient.phone_number || !assignedDevice || !assignedDevice.is_active) && (
                  <p className="text-[11px] text-clinical-warning">
                    {!selectedPatient.phone_number
                      ? 'Note: Selected patient has no phone number registered — prescription will save cleanly, SMS queue will report missing phone.'
                      : 'Note: Selected patient has no active SIM800L device assigned — prescription will save cleanly, SMS queue will report missing active device.'}
                  </p>
                )}
              </div>
            )}
          </div>

          {/* 20x4 LCD Preview */}
          <div className="pt-2">
            <div className="flex items-center justify-between mb-2">
              <span className="text-xs font-semibold text-clinical-muted flex items-center gap-1.5">
                <Monitor className="w-3.5 h-3.5 text-clinical-muted" />
                Live 20x4 LCD Display Simulation (Hardware Inbox Preview)
              </span>
              <div className="flex gap-1">
                {[1, 2, 3, 4].map(p => (
                  <button
                    key={p}
                    type="button"
                    onClick={() => setPreviewPage(p)}
                    className={`px-2 py-0.5 rounded text-[11px] font-mono tabular-nums border transition-colors ${
                      previewPage === p
                        ? 'bg-clinical-accent-soft text-clinical-accent border-clinical-accent-border font-semibold'
                        : 'bg-recessed text-clinical-muted border-clinical-border hover:text-clinical-text'
                    }`}
                  >
                    Pg {p}
                  </button>
                ))}
              </div>
            </div>
            <LCDScreen
              page={previewPage}
              prescription={{
                ...form,
                patient_code: selectedPatient?.patient_id || 'P001',
              }}
            />
          </div>

          <div className="flex gap-3 pt-3 border-t border-clinical-border">
            <button type="button" className="btn-secondary flex-1" onClick={onClose}>
              Cancel
            </button>
            <button
              type="submit"
              className="btn-primary flex-1"
              disabled={mutation.isPending}
            >
              <Send className="w-4 h-4" />
              {mutation.isPending ? 'Dispatching…' : 'Issue Prescription'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

function PrescriptionDetailModal({
  prescription,
  onClose,
}: {
  prescription: Prescription;
  onClose: () => void;
}) {
  const [activePage, setActivePage] = useState<number>(1);

  return (
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 p-4 overflow-y-auto">
      <div className="card w-full max-w-2xl my-8">
        <div className="flex items-center justify-between pb-4 border-b border-clinical-border">
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-clinical-text font-semibold text-lg tabular-nums">Prescription #{prescription.id}</h2>
              <StatusBadge
                status={prescription.status}
                deliveredAt={prescription.delivered_at}
                acknowledgedAt={prescription.acknowledged_at}
              />
            </div>
            <p className="text-clinical-muted text-xs mt-0.5 tabular-nums">
              Issued for Patient {prescription.patient_code || prescription.patient_id} · Device {prescription.device_code || 'Unlinked'}
            </p>
          </div>
          <button onClick={onClose} className="text-clinical-muted hover:text-clinical-text p-1 rounded hover:bg-recessed">
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="mt-4 space-y-4">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 bg-recessed p-3 rounded-lg border border-clinical-border">
            <div>
              <div className="text-[11px] text-clinical-muted font-medium">PATIENT</div>
              <div className="text-xs text-clinical-text font-semibold mt-0.5">
                {prescription.patient_name || prescription.patient_code || `ID ${prescription.patient_id}`}
              </div>
            </div>
            <div>
              <div className="text-[11px] text-clinical-muted font-medium">DEVICE</div>
              <div className="text-xs text-clinical-accent font-mono tabular-nums mt-0.5">
                {prescription.device_code || 'ESP32-001'}
              </div>
            </div>
            <div>
              <div className="text-[11px] text-clinical-muted font-medium">ISSUED AT</div>
              <div className="text-xs text-clinical-text font-mono tabular-nums mt-0.5">
                {format(new Date(prescription.created_at), 'MM/dd HH:mm')}
              </div>
            </div>
            <div>
              <div className="text-[11px] text-clinical-muted font-medium">STATUS</div>
              <div className="text-xs font-semibold mt-0.5 text-clinical-text">
                {prescription.status}
              </div>
            </div>
          </div>

          <div className="space-y-3">
            <div className="p-3 bg-recessed rounded-lg border border-clinical-border">
              <div className="text-xs font-semibold text-clinical-accent uppercase tracking-wider mb-1">Clinical Assessment</div>
              <div className="text-clinical-text text-sm font-medium">{prescription.assessment}</div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <div className="p-3 bg-recessed rounded-lg border border-clinical-border">
                <div className="text-xs font-semibold text-clinical-muted uppercase tracking-wider mb-1">Medication</div>
                <div className="text-clinical-text text-sm">{prescription.medication}</div>
              </div>
              <div className="p-3 bg-recessed rounded-lg border border-clinical-border">
                <div className="text-xs font-semibold text-clinical-muted uppercase tracking-wider mb-1">Dosage</div>
                <div className="text-clinical-text text-sm">{prescription.dosage}</div>
              </div>
              <div className="p-3 bg-recessed rounded-lg border border-clinical-border">
                <div className="text-xs font-semibold text-clinical-muted uppercase tracking-wider mb-1">Schedule</div>
                <div className="text-clinical-text text-sm">{prescription.frequency} ({prescription.duration})</div>
              </div>
            </div>

            {(prescription.instructions || prescription.follow_up_date) && (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {prescription.instructions && (
                  <div className="p-3 bg-recessed rounded-lg border border-clinical-border">
                    <div className="text-xs font-semibold text-clinical-muted uppercase tracking-wider mb-1">Instructions</div>
                    <div className="text-clinical-text text-xs">{prescription.instructions}</div>
                  </div>
                )}
                {prescription.follow_up_date && (
                  <div className="p-3 bg-recessed rounded-lg border border-clinical-border">
                    <div className="text-xs font-semibold text-clinical-muted uppercase tracking-wider mb-1">Follow-up Date</div>
                    <div className="text-clinical-text text-xs font-mono tabular-nums">{prescription.follow_up_date}</div>
                  </div>
                )}
              </div>
            )}
          </div>

          <div className="p-3 bg-recessed rounded-lg border border-clinical-border">
            <div className="text-xs font-semibold text-clinical-muted mb-2 uppercase">Telemetry Timeline</div>
            <div className="space-y-2 text-xs tabular-nums">
              <div className="flex items-center justify-between text-clinical-text">
                <span>1. Issued by Doctor:</span>
                <span className="font-mono text-clinical-muted">{format(new Date(prescription.created_at), 'yyyy-MM-dd HH:mm:ss')}</span>
              </div>
              <div className="flex items-center justify-between text-clinical-text">
                <span>2. Delivered to Device Inbox:</span>
                <span className="font-mono">
                  {prescription.delivered_at ? (
                    <span className="text-clinical-accent font-semibold">{format(new Date(prescription.delivered_at), 'yyyy-MM-dd HH:mm:ss')}</span>
                  ) : (
                    <span className="text-clinical-warning italic">Awaiting device poll…</span>
                  )}
                </span>
              </div>
              <div className="flex items-center justify-between text-clinical-text">
                <span>3. Patient Confirmed (Hardware):</span>
                <span className="font-mono">
                  {prescription.acknowledged_at ? (
                    <span className="text-clinical-success font-semibold">{format(new Date(prescription.acknowledged_at), 'yyyy-MM-dd HH:mm:ss')}</span>
                  ) : (
                    <span className="text-clinical-muted italic">Pending confirmation…</span>
                  )}
                </span>
              </div>
            </div>
          </div>

          <div>
            <div className="flex items-center justify-between mb-2">
              <span className="text-xs font-semibold text-clinical-muted flex items-center gap-1.5">
                <Monitor className="w-3.5 h-3.5" />
                20x4 LCD Display Simulator
              </span>
              <div className="flex gap-1">
                {[1, 2, 3, 4].map(p => (
                  <button
                    key={p}
                    onClick={() => setActivePage(p)}
                    className={`px-2.5 py-0.5 rounded text-[11px] font-mono tabular-nums border transition-colors ${
                      activePage === p
                        ? 'bg-clinical-accent-soft text-clinical-accent border-clinical-accent-border font-semibold'
                        : 'bg-recessed text-clinical-muted border-clinical-border hover:text-clinical-text'
                    }`}
                  >
                    Page {p}
                  </button>
                ))}
              </div>
            </div>
            <LCDScreen page={activePage} prescription={prescription} />
          </div>

          <div className="pt-2 flex justify-end">
            <button className="btn-secondary text-xs" onClick={onClose}>
              Close
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

export default function PrescriptionsPage() {
  const [searchTerm, setSearchTerm] = useState('');
  const [statusFilter, setStatusFilter] = useState<string>('All');
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [selectedPrescription, setSelectedPrescription] = useState<Prescription | null>(null);
  const [dispatchToast, setDispatchToast] = useState<{
    variant: 'success' | 'warning' | 'info';
    title: string;
    detail?: string;
  } | null>(null);

  useEffect(() => {
    if (!dispatchToast) return;
    const timer = window.setTimeout(() => setDispatchToast(null), 9000);
    return () => window.clearTimeout(timer);
  }, [dispatchToast]);

  const handlePrescriptionCreated = (rx: Prescription) => {
    if (rx.sms_queued) {
      setDispatchToast({
        variant: 'success',
        title: `Prescription #${rx.id} saved and SIM800L SMS queued`,
        detail: rx.sms_message_ref ? `Outbound message ref: ${rx.sms_message_ref}` : undefined,
      });
    } else if (rx.sms_error) {
      setDispatchToast({
        variant: 'warning',
        title: `Prescription #${rx.id} saved, but SMS was not queued`,
        detail: rx.sms_error,
      });
    } else {
      setDispatchToast({
        variant: 'info',
        title: `Prescription #${rx.id} saved to clinical directives`,
        detail: 'Outbound SIM800L SMS dispatch was disabled for this prescription.',
      });
    }
  };

  const { data, isLoading } = useQuery({
    queryKey: ['prescriptions', statusFilter],
    queryFn: () => api.getPrescriptions({
      status: statusFilter === 'All' ? undefined : statusFilter,
      size: 100,
    }),
    refetchInterval: 6000,
  });

  const prescriptions = data?.items ?? [];

  const filteredPrescriptions = useMemo(() => {
    if (!searchTerm) return prescriptions;
    const term = searchTerm.toLowerCase();
    return prescriptions.filter(p =>
      p.assessment.toLowerCase().includes(term) ||
      p.medication.toLowerCase().includes(term) ||
      (p.patient_code && p.patient_code.toLowerCase().includes(term)) ||
      (p.patient_name && p.patient_name.toLowerCase().includes(term)) ||
      (p.device_code && p.device_code.toLowerCase().includes(term))
    );
  }, [prescriptions, searchTerm]);

  const stats = useMemo(() => {
    return {
      total: prescriptions.length,
      pending: prescriptions.filter(p => p.status === 'Pending').length,
      delivered: prescriptions.filter(p => p.status === 'Delivered').length,
      acknowledged: prescriptions.filter(p => p.status === 'Acknowledged').length,
    };
  }, [prescriptions]);

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-3 border-b border-clinical-border">
        <div>
          <h1 className="text-xl font-bold text-clinical-text flex items-center gap-2">
            <FileText className="w-5 h-5 text-clinical-muted" />
            Doctor-to-Patient Prescriptions
          </h1>
          <p className="text-clinical-muted text-xs mt-0.5">
            Issue clinical directives and automatically dispatch concise medication instructions via SIM800L GSM SMS.
          </p>
        </div>
        <button
          onClick={() => setShowCreateModal(true)}
          className="btn-primary flex items-center gap-2 self-start sm:self-auto"
        >
          <Plus className="w-4 h-4" />
          Issue Prescription
        </button>
      </div>

      {dispatchToast && (
        <div
          role="status"
          className={`p-3.5 rounded-lg border flex items-start justify-between gap-3 text-xs ${
            dispatchToast.variant === 'success'
              ? 'bg-clinical-success-bg border-[var(--status-success-border)] text-clinical-success'
              : dispatchToast.variant === 'warning'
              ? 'bg-clinical-warning-bg border-[var(--status-warn-border)] text-clinical-warning'
              : 'bg-clinical-accent-soft border-clinical-accent-border text-clinical-accent'
          }`}
        >
          <div className="flex items-start gap-2.5">
            {dispatchToast.variant === 'success' ? (
              <CheckCircle className="w-4 h-4 mt-0.5 flex-shrink-0" />
            ) : dispatchToast.variant === 'warning' ? (
              <AlertCircle className="w-4 h-4 mt-0.5 flex-shrink-0" />
            ) : (
              <MessageSquare className="w-4 h-4 mt-0.5 flex-shrink-0" />
            )}
            <div>
              <div className="font-semibold">{dispatchToast.title}</div>
              {dispatchToast.detail && (
                <div className="mt-0.5 opacity-90 font-mono text-[11px]">{dispatchToast.detail}</div>
              )}
            </div>
          </div>
          <button
            type="button"
            onClick={() => setDispatchToast(null)}
            className="text-current opacity-70 hover:opacity-100"
            aria-label="Dismiss status message"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* KPI Row — Restrained clinical surface with clean counts */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
        <div className="stat-card">
          <div className="text-clinical-muted text-xs font-medium uppercase tracking-wider">Total Issued</div>
          <div className="text-2xl font-semibold text-clinical-text font-mono tabular-nums mt-2">{stats.total}</div>
        </div>
        <div className="stat-card">
          <div className="text-clinical-muted text-xs font-medium uppercase tracking-wider flex items-center justify-between">
            <span>Pending Delivery</span>
            <span className="w-2 h-2 rounded-full bg-clinical-warning" />
          </div>
          <div className="text-2xl font-semibold text-clinical-text font-mono tabular-nums mt-2">{stats.pending}</div>
        </div>
        <div className="stat-card">
          <div className="text-clinical-muted text-xs font-medium uppercase tracking-wider flex items-center justify-between">
            <span>Delivered</span>
            <span className="w-2 h-2 rounded-full bg-clinical-accent" />
          </div>
          <div className="text-2xl font-semibold text-clinical-text font-mono tabular-nums mt-2">{stats.delivered}</div>
        </div>
        <div className="stat-card">
          <div className="text-clinical-muted text-xs font-medium uppercase tracking-wider flex items-center justify-between">
            <span>Acknowledged</span>
            <span className="w-2 h-2 rounded-full bg-clinical-success" />
          </div>
          <div className="text-2xl font-semibold text-clinical-text font-mono tabular-nums mt-2">{stats.acknowledged}</div>
        </div>
      </div>

      <div className="card p-3 flex flex-col sm:flex-row items-center justify-between gap-3">
        <div className="relative w-full sm:w-72">
          <Search className="w-4 h-4 text-clinical-muted absolute left-3 top-2.5" />
          <input
            className="input pl-9 py-1.5 text-xs"
            placeholder="Search patient, medication, diagnosis…"
            value={searchTerm}
            onChange={e => setSearchTerm(e.target.value)}
          />
        </div>

        <div className="flex gap-1 w-full sm:w-auto overflow-x-auto">
          {['All', 'Pending', 'Delivered', 'Acknowledged'].map(status => (
            <button
              key={status}
              onClick={() => setStatusFilter(status)}
              className={`px-3 py-1.5 rounded-md text-xs font-medium border transition-colors ${
                statusFilter === status
                  ? 'bg-clinical-accent-soft text-clinical-accent border-clinical-accent-border font-semibold'
                  : 'border-transparent text-clinical-muted hover:text-clinical-text hover:bg-recessed'
              }`}
            >
              {status}
            </button>
          ))}
        </div>
      </div>

      <div className="card overflow-hidden p-0">
        {isLoading ? (
          <div className="text-center py-12 text-clinical-muted text-xs">
            <Clock className="w-5 h-5 animate-spin mx-auto mb-2 text-clinical-accent" />
            Loading prescriptions…
          </div>
        ) : filteredPrescriptions.length === 0 ? (
          <div className="text-center py-12 text-clinical-muted text-xs">
            No prescriptions found. Click &quot;Issue Prescription&quot; to send clinical directives.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-clinical-border text-left bg-recessed text-clinical-muted">
                  <th className="py-3 px-4 font-semibold uppercase tracking-wider">ID / Date</th>
                  <th className="py-3 px-4 font-semibold uppercase tracking-wider">Patient</th>
                  <th className="py-3 px-4 font-semibold uppercase tracking-wider">Device</th>
                  <th className="py-3 px-4 font-semibold uppercase tracking-wider">Assessment</th>
                  <th className="py-3 px-4 font-semibold uppercase tracking-wider">Medication &amp; Regimen</th>
                  <th className="py-3 px-4 font-semibold uppercase tracking-wider">Status</th>
                  <th className="py-3 px-4 font-semibold uppercase tracking-wider text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-clinical-border">
                {filteredPrescriptions.map(p => (
                  <tr key={p.id} className="table-row">
                    <td className="py-3 px-4 tabular-nums">
                      <div className="font-mono text-xs text-clinical-text font-semibold">#{p.id}</div>
                      <div className="text-[11px] text-clinical-muted font-mono">
                        {format(new Date(p.created_at), 'MM/dd HH:mm')}
                      </div>
                    </td>
                    <td className="py-3 px-4">
                      <div className="text-xs font-semibold text-clinical-text">
                        {p.patient_name || p.patient_code || `P${p.patient_id}`}
                      </div>
                      <div className="text-[11px] text-clinical-muted font-mono tabular-nums">
                        {p.patient_code}
                      </div>
                    </td>
                    <td className="py-3 px-4">
                      <span className="font-mono tabular-nums text-xs text-clinical-accent">
                        {p.device_code || 'ESP32-001'}
                      </span>
                    </td>
                    <td className="py-3 px-4">
                      <div className="text-xs text-clinical-text font-medium max-w-[200px] truncate" title={p.assessment}>
                        {p.assessment}
                      </div>
                    </td>
                    <td className="py-3 px-4">
                      <div className="text-xs text-clinical-text font-medium">
                        {p.medication}
                      </div>
                      <div className="text-[11px] text-clinical-muted tabular-nums">
                        {p.dosage} · {p.frequency} ({p.duration})
                      </div>
                    </td>
                    <td className="py-3 px-4">
                      <StatusBadge
                        status={p.status}
                        deliveredAt={p.delivered_at}
                        acknowledgedAt={p.acknowledged_at}
                      />
                      {p.acknowledged_at && (
                        <div className="text-[10px] text-clinical-success font-mono tabular-nums mt-0.5">
                          Ack: {format(new Date(p.acknowledged_at), 'HH:mm:ss')}
                        </div>
                      )}
                    </td>
                    <td className="py-3 px-4 text-right">
                      <button
                        onClick={() => setSelectedPrescription(p)}
                        className="btn-secondary inline-flex items-center gap-1.5 px-2.5 py-1 text-xs"
                      >
                        <Eye className="w-3.5 h-3.5" />
                        Details
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {showCreateModal && (
        <CreatePrescriptionModal
          onClose={() => setShowCreateModal(false)}
          onCreated={handlePrescriptionCreated}
        />
      )}
      {selectedPrescription && (
        <PrescriptionDetailModal
          prescription={selectedPrescription}
          onClose={() => setSelectedPrescription(null)}
        />
      )}
    </div>
  );
}
