import { useState, useEffect, useMemo, useRef } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { Link, useSearchParams } from 'react-router-dom';
import {
  MessageSquare, Send, Search, Phone, Cpu, Check, CheckCheck, Clock,
  AlertTriangle, Radio, RefreshCw, RotateCw, Eye, User, Edit3, X,
  ArrowDownLeft, ArrowUpRight, ShieldAlert, ShieldCheck, HelpCircle, Smartphone
} from 'lucide-react';
import { api } from '../services/api';
import type {
  PatientConversationSummary,
  PatientMessage,
  MessageStatus,
} from '../types';
import { format, formatDistanceToNow } from 'date-fns';

function generateIdempotencyKey(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `doc-${crypto.randomUUID()}`;
  }
  return `doc-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

const GSM7_BASIC_SET = new Set(
  Array.from(
    "@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞ\x1bÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?¡ABCDEFGHIJKLMNO" +
    "PQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà"
  )
);
const GSM7_EXT_SET = new Set(Array.from("\f^{}\\[~]|€"));

function analyzeSmsComposer(text: string): {
  encoding: 'GSM7' | 'UCS2' | 'UNSUPPORTED';
  charCount: number;
  units: number;
  segments: number;
  unsupportedChar?: string;
} {
  if (!text) {
    return { encoding: 'GSM7', charCount: 0, units: 0, segments: 0 };
  }
  const chars = Array.from(text);
  for (const ch of chars) {
    const cp = ch.codePointAt(0) ?? 0;
    if (cp > 0xffff || (cp >= 0xd800 && cp <= 0xdfff)) {
      return {
        encoding: 'UNSUPPORTED',
        charCount: text.length,
        units: text.length,
        segments: 0,
        unsupportedChar: `U+${cp.toString(16).toUpperCase()}`,
      };
    }
  }
  const costs: number[] = chars.map((ch) =>
    GSM7_BASIC_SET.has(ch) && ch !== '\x1b' ? 1 : GSM7_EXT_SET.has(ch) ? 2 : 0
  );
  const isPureGsm7 = costs.every((c) => c > 0);
  if (isPureGsm7) {
    const totalSeptets = costs.reduce<number>((s, c) => s + c, 0);
    if (totalSeptets <= 160) {
      return { encoding: 'GSM7', charCount: chars.length, units: totalSeptets, segments: 1 };
    }
    let segs = 0;
    let cur = 0;
    for (const c of costs) {
      if (cur + c > 153) {
        segs += 1;
        cur = c;
      } else {
        cur += c;
      }
    }
    if (cur > 0) segs += 1;
    return { encoding: 'GSM7', charCount: chars.length, units: totalSeptets, segments: segs };
  }
  const ucs2Units = text.length;
  const segs = ucs2Units <= 70 ? 1 : Math.ceil(ucs2Units / 67);
  return { encoding: 'UCS2', charCount: chars.length, units: ucs2Units, segments: segs };
}

function MessageStatusBadge({ message }: { message: PatientMessage }) {
  const s: MessageStatus = message.status;
  switch (s) {
    case 'PENDING':
      return (
        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium bg-amber-500/15 text-amber-600 dark:text-amber-300 border border-amber-500/30">
          <Clock className="w-3 h-3" />
          Pending Device Poll
        </span>
      );
    case 'PARTIAL_RETRY':
      return (
        <span
          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium bg-violet-500/15 text-violet-700 dark:text-violet-300 border border-violet-500/30"
          title="Previously accepted segments remain locked; ESP32 will only transmit remaining eligible segments."
        >
          <RotateCw className="w-3 h-3" />
          Partial Retry Pending ({message.segments_accepted ?? 0}/{message.total_segments ?? 1} locked)
        </span>
      );
    case 'QUEUED':
      return (
        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium bg-sky-500/15 text-sky-600 dark:text-sky-300 border border-sky-500/30">
          <Cpu className="w-3 h-3" />
          Queued on ESP32
        </span>
      );
    case 'SENT_TO_MODEM':
      return (
        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium bg-indigo-500/15 text-indigo-600 dark:text-indigo-300 border border-indigo-500/30">
          <Radio className="w-3 h-3 animate-pulse" />
          Sent to SIM800L Modem
        </span>
      );
    case 'NETWORK_ACCEPTED':
      return (
        <span
          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium bg-cyan-500/15 text-cyan-700 dark:text-cyan-300 border border-cyan-500/30"
          title="Accepted by GSM carrier (+CMGS). Waiting for actual delivery report (+CDS); not marked Delivered."
        >
          <Check className="w-3 h-3" />
          Carrier Accepted (+CMGS)
        </span>
      );
    case 'DELIVERED':
      return (
        <span
          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30"
          title="Confirmed delivered by GSM delivery report (+CDS)"
        >
          <CheckCheck className="w-3 h-3" />
          Confirmed Delivered (+CDS)
        </span>
      );
    case 'DELIVERY_UNCERTAIN':
      return (
        <span
          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium bg-orange-500/15 text-orange-700 dark:text-orange-300 border border-orange-500/30"
          title="Power or GPRS link lost after AT+CMGS submission; carrier acceptance unknown. Not auto-resent to prevent duplicate SMS."
        >
          <HelpCircle className="w-3 h-3" />
          Delivery Uncertain
        </span>
      );
    case 'FAILED':
      return (
        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium bg-rose-500/15 text-rose-600 dark:text-rose-300 border border-rose-500/30">
          <AlertTriangle className="w-3 h-3" />
          Transmission Failed
        </span>
      );
    case 'RECEIVED':
      return (
        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-amber-500/20 text-amber-700 dark:text-amber-300 border border-amber-500/40">
          <span className="w-1.5 h-1.5 rounded-full bg-amber-500 animate-pulse" />
          Unread · Needs Review
        </span>
      );
    case 'READ_BY_DOCTOR':
      return (
        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30">
          <Eye className="w-3 h-3" />
          Reviewed by Doctor
        </span>
      );
    default:
      return <span className="badge-gray text-[11px]">{s}</span>;
  }
}

function EditPatientPhoneModal({
  patient,
  onClose,
}: {
  patient: PatientConversationSummary;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const [phone, setPhone] = useState(patient.phone_number ?? '');
  const [error, setError] = useState('');

  const mutation = useMutation({
    mutationFn: () =>
      api.updatePatient(patient.patient_id, {
        phone_number: phone.trim() || null,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['conversations'] });
      qc.invalidateQueries({ queryKey: ['patients'] });
      qc.invalidateQueries({ queryKey: ['patient', patient.patient_id] });
      onClose();
    },
    onError: (e: any) => {
      setError(e.response?.data?.detail || e.message || 'Failed to update phone number.');
    },
  });

  return (
    <div className="fixed inset-0 bg-black/65 backdrop-blur-sm flex items-center justify-center z-50 p-4">
      <div className="card w-full max-w-md shadow-2xl">
        <div className="flex items-center justify-between pb-3 mb-4 border-b border-slate-200 dark:border-charcoal-700">
          <div>
            <h2 className="text-base font-semibold text-slate-900 dark:text-slate-100 flex items-center gap-2">
              <Phone className="w-4 h-4 text-cyan-500" />
              Patient Registered Phone
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
              {patient.full_name} ({patient.patient_id})
            </p>
          </div>
          <button
            onClick={onClose}
            className="p-1 rounded-lg text-slate-400 hover:text-slate-700 dark:hover:text-slate-200"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {error && (
          <div className="mb-3 p-2.5 rounded-lg bg-rose-500/10 border border-rose-500/30 text-xs text-rose-500">
            {error}
          </div>
        )}

        <form
          onSubmit={(e) => {
            e.preventDefault();
            mutation.mutate();
          }}
          className="space-y-4"
        >
          <div>
            <label className="label">Mobile Number for SIM800L SMS</label>
            <input
              className="input font-mono"
              placeholder="e.g. +8801712345678"
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
            />
            <span className="text-[11px] text-slate-500 mt-1 block">
              Used as default recipient when sending SMS directives via SIM800L.
            </span>
          </div>

          <div className="flex gap-2.5 pt-2">
            <button type="button" className="btn-secondary flex-1 text-xs" onClick={onClose}>
              Cancel
            </button>
            <button
              type="submit"
              className="btn-primary flex-1 text-xs"
              disabled={mutation.isPending}
            >
              {mutation.isPending ? 'Saving…' : 'Save Phone Number'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

function VerifyPhoneModal({
  patient,
  onClose,
}: {
  patient: PatientConversationSummary;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const [otpCode, setOtpCode] = useState('');
  const [feedback, setFeedback] = useState('');
  const [error, setError] = useState('');

  const invalidateAll = () => {
    qc.invalidateQueries({ queryKey: ['conversations'] });
    qc.invalidateQueries({ queryKey: ['patients'] });
    qc.invalidateQueries({ queryKey: ['patient', patient.patient_id] });
    qc.invalidateQueries({ queryKey: ['patient-messages', patient.patient_id] });
  };

  const requestChallengeMutation = useMutation({
    mutationFn: () => api.requestPatientPhoneVerification(patient.patient_id),
    onSuccess: (res) => {
      setError('');
      setFeedback(res.advisory_note);
      invalidateAll();
    },
    onError: (e: any) => {
      setError(e.response?.data?.detail || e.message || 'Failed to send verification SMS.');
    },
  });

  const clinicVerifyMutation = useMutation({
    mutationFn: () =>
      api.verifyPatientPhone(patient.patient_id, { method: 'manual_clinic_check' }),
    onSuccess: () => {
      invalidateAll();
      onClose();
    },
    onError: (e: any) => {
      setError(e.response?.data?.detail || e.message || 'Failed to verify phone number.');
    },
  });

  const otpVerifyMutation = useMutation({
    mutationFn: () =>
      api.verifyPatientPhone(patient.patient_id, {
        method: 'otp_confirmed',
        verification_code: otpCode.trim(),
      }),
    onSuccess: () => {
      invalidateAll();
      onClose();
    },
    onError: (e: any) => {
      setError(e.response?.data?.detail || e.message || 'Invalid or expired verification code.');
    },
  });

  const unverifyMutation = useMutation({
    mutationFn: () => api.unverifyPatientPhone(patient.patient_id),
    onSuccess: () => {
      invalidateAll();
      onClose();
    },
    onError: (e: any) => {
      setError(e.response?.data?.detail || e.message || 'Failed to revoke verification.');
    },
  });

  return (
    <div className="fixed inset-0 bg-black/65 backdrop-blur-sm flex items-center justify-center z-50 p-4">
      <div className="card w-full max-w-lg shadow-2xl space-y-4">
        <div className="flex items-center justify-between pb-3 border-b border-slate-200 dark:border-charcoal-700">
          <div>
            <h2 className="text-base font-semibold text-slate-900 dark:text-slate-100 flex items-center gap-2">
              <ShieldCheck className="w-4 h-4 text-emerald-500" />
              Patient Phone Registration &amp; Verification
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
              {patient.full_name} ({patient.patient_id}) ·{' '}
              <span className="font-mono">{patient.phone_number || 'Unregistered'}</span>
            </p>
          </div>
          <button
            onClick={onClose}
            className="p-1 rounded-lg text-slate-400 hover:text-slate-700 dark:hover:text-slate-200"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-2.5 rounded-lg bg-slate-100 dark:bg-navy-950/70 border border-slate-200 dark:border-charcoal-700 text-[11px] text-slate-600 dark:text-slate-400">
          <strong>Security Policy:</strong> Verification confirms SMS routing reachability for this registered number.
          Incoming GSM Caller ID is always recorded as advisory clinical metadata and is never treated as strong cryptographic authentication.
        </div>

        {error && (
          <div className="p-2.5 rounded-lg bg-rose-500/10 border border-rose-500/30 text-xs text-rose-500">
            {error}
          </div>
        )}

        {feedback && (
          <div className="p-2.5 rounded-lg bg-cyan-500/10 border border-cyan-500/30 text-xs text-cyan-700 dark:text-cyan-300">
            {feedback}
          </div>
        )}

        <div className="space-y-3">
          <div className="p-3 rounded-lg border border-slate-200 dark:border-charcoal-700 space-y-2">
            <div className="text-xs font-semibold text-slate-800 dark:text-slate-200">
              Option 1: In-Clinic / Callback Verification
            </div>
            <p className="text-[11px] text-slate-500 dark:text-slate-400">
              Use when clinician directly confirmed ownership of the handset in person or by voice call.
            </p>
            <button
              type="button"
              onClick={() => clinicVerifyMutation.mutate()}
              disabled={!patient.phone_number || clinicVerifyMutation.isPending}
              className="btn-primary text-xs w-full"
            >
              <ShieldCheck className="w-3.5 h-3.5" />
              {clinicVerifyMutation.isPending ? 'Verifying…' : 'Mark Phone Verified (Clinic Check)'}
            </button>
          </div>

          <div className="p-3 rounded-lg border border-slate-200 dark:border-charcoal-700 space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <div className="text-xs font-semibold text-slate-800 dark:text-slate-200">
                Option 2: 6-Digit SMS OTP Challenge (via SIM800L)
              </div>
              <button
                type="button"
                onClick={() => requestChallengeMutation.mutate()}
                disabled={!patient.phone_number || !patient.device_is_active || requestChallengeMutation.isPending}
                className="btn-secondary text-[11px] py-1 px-2.5"
              >
                {requestChallengeMutation.isPending ? 'Queuing SMS…' : 'Send Verification SMS'}
              </button>
            </div>
            <p className="text-[11px] text-slate-500 dark:text-slate-400">
              Queues an OTP via SIM800L. Patient may reply <span className="font-mono">VERIFY &lt;CODE&gt;</span> by SMS or read the 6-digit code below:
            </p>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (otpCode.trim()) otpVerifyMutation.mutate();
              }}
              className="flex gap-2"
            >
              <input
                className="input font-mono text-xs flex-1"
                placeholder="Enter 6-digit OTP code"
                value={otpCode}
                maxLength={12}
                onChange={(e) => setOtpCode(e.target.value)}
              />
              <button
                type="submit"
                disabled={!otpCode.trim() || otpVerifyMutation.isPending}
                className="btn-secondary text-xs px-3"
              >
                Confirm OTP
              </button>
            </form>
          </div>
        </div>

        <div className="flex items-center justify-between gap-2 pt-2 border-t border-slate-200 dark:border-charcoal-700">
          {patient.phone_verified ? (
            <button
              type="button"
              onClick={() => unverifyMutation.mutate()}
              disabled={unverifyMutation.isPending}
              className="text-xs text-rose-500 hover:underline"
            >
              Revoke Phone Verification
            </button>
          ) : (
            <span className="text-[11px] text-slate-400">
              Changing phone number automatically resets verification.
            </span>
          )}
          <button type="button" className="btn-secondary text-xs" onClick={onClose}>
            Close
          </button>
        </div>
      </div>
    </div>
  );
}

export default function PatientCommunicationPage() {
  const qc = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const initialPatientParam = searchParams.get('patient');

  const [search, setSearch] = useState('');
  const [selectedPatientCode, setSelectedPatientCode] = useState<string | null>(
    initialPatientParam
  );
  const [directionFilter, setDirectionFilter] = useState<'ALL' | 'INCOMING' | 'OUTGOING' | 'UNREAD'>('ALL');
  const [composerBody, setComposerBody] = useState('');
  const [overridePhone, setOverridePhone] = useState('');
  const [useCustomRecipient, setUseCustomRecipient] = useState(false);
  const [idempotencyKey, setIdempotencyKey] = useState<string>(() => generateIdempotencyKey());
  const [sendError, setSendError] = useState('');
  const [showPhoneModal, setShowPhoneModal] = useState(false);
  const [showVerifyModal, setShowVerifyModal] = useState(false);

  const feedBottomRef = useRef<HTMLDivElement | null>(null);

  // 1. Fetch patient conversation directory
  const {
    data: conversations,
    isLoading: convLoading,
    refetch: refetchConversations,
  } = useQuery({
    queryKey: ['conversations', search],
    queryFn: () => api.getConversations({ search: search || undefined }),
    refetchInterval: 8000,
  });

  // Auto-select initial patient from URL or first conversation item
  useEffect(() => {
    if (!conversations || conversations.length === 0) return;
    if (initialPatientParam) {
      const match = conversations.find((c) => c.patient_id === initialPatientParam);
      if (match && selectedPatientCode !== match.patient_id) {
        setSelectedPatientCode(match.patient_id);
        return;
      }
    }
    if (!selectedPatientCode || !conversations.some((c) => c.patient_id === selectedPatientCode)) {
      setSelectedPatientCode(conversations[0].patient_id);
    }
  }, [conversations, initialPatientParam, selectedPatientCode]);

  const selectedPatient = useMemo(() => {
    if (!conversations || !selectedPatientCode) return null;
    return conversations.find((c) => c.patient_id === selectedPatientCode) ?? null;
  }, [conversations, selectedPatientCode]);

  // 2. Fetch selected patient's message history
  const {
    data: messageHistory,
    isLoading: msgsLoading,
    isFetching: msgsFetching,
    refetch: refetchMessages,
  } = useQuery({
    queryKey: ['patient-messages', selectedPatientCode],
    queryFn: () => api.getPatientMessages(selectedPatientCode!, { order: 'asc', size: 200 }),
    enabled: !!selectedPatientCode,
    refetchInterval: 5000,
  });

  const filteredMessages = useMemo(() => {
    const items = messageHistory?.items ?? [];
    if (directionFilter === 'ALL') return items;
    if (directionFilter === 'INCOMING') return items.filter((m) => m.direction === 'INCOMING');
    if (directionFilter === 'OUTGOING') return items.filter((m) => m.direction === 'OUTGOING');
    if (directionFilter === 'UNREAD') {
      return items.filter((m) => m.direction === 'INCOMING' && m.status === 'RECEIVED');
    }
    return items;
  }, [messageHistory, directionFilter]);

  const selectPatient = (patientCode: string) => {
    setSelectedPatientCode(patientCode);
    setSearchParams({ patient: patientCode });
    setSendError('');
    setUseCustomRecipient(false);
    setOverridePhone('');
    setIdempotencyKey(generateIdempotencyKey());
  };

  // Scroll feed to bottom when message count increases
  const prevCountRef = useRef<number>(0);
  useEffect(() => {
    const count = messageHistory?.items?.length ?? 0;
    if (count > prevCountRef.current) {
      feedBottomRef.current?.scrollIntoView({ behavior: 'smooth' });
    }
    prevCountRef.current = count;
  }, [messageHistory?.items?.length]);

  // 3. Mutations
  const sendMutation = useMutation({
    mutationFn: () => {
      if (!selectedPatient) throw new Error('No patient selected');
      return api.sendPatientMessage(selectedPatient.patient_id, {
        body: composerBody.trim(),
        recipient_phone: useCustomRecipient && overridePhone.trim() ? overridePhone.trim() : undefined,
        device_id: selectedPatient.device_db_id ?? undefined,
        idempotency_key: idempotencyKey,
      });
    },
    onSuccess: () => {
      setComposerBody('');
      setSendError('');
      setIdempotencyKey(generateIdempotencyKey());
      qc.invalidateQueries({ queryKey: ['patient-messages', selectedPatientCode] });
      qc.invalidateQueries({ queryKey: ['conversations'] });
      qc.invalidateQueries({ queryKey: ['unread-messages-count'] });
    },
    onError: (e: any) => {
      setSendError(e.response?.data?.detail || e.message || 'Failed to queue outgoing SMS.');
    },
  });

  const reviewSingleMutation = useMutation({
    mutationFn: (messageUid: string) => api.reviewMessage(messageUid),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['patient-messages', selectedPatientCode] });
      qc.invalidateQueries({ queryKey: ['conversations'] });
      qc.invalidateQueries({ queryKey: ['unread-messages-count'] });
    },
  });

  const reviewAllMutation = useMutation({
    mutationFn: (patientCode: string) => api.markPatientMessagesReviewed(patientCode),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['patient-messages', selectedPatientCode] });
      qc.invalidateQueries({ queryKey: ['conversations'] });
      qc.invalidateQueries({ queryKey: ['unread-messages-count'] });
    },
  });

  const [uncertainRetryTarget, setUncertainRetryTarget] = useState<string | null>(null);

  const retryMutation = useMutation({
    mutationFn: ({
      messageUid,
      options,
    }: {
      messageUid: string;
      options?: { confirm_uncertain_resend?: boolean };
    }) => api.retryMessage(messageUid, options),
    onSuccess: () => {
      setUncertainRetryTarget(null);
      qc.invalidateQueries({ queryKey: ['patient-messages', selectedPatientCode] });
      qc.invalidateQueries({ queryKey: ['conversations'] });
    },
  });

  const totalUnreadGlobal = useMemo(
    () => (conversations ?? []).reduce((sum, c) => sum + c.unread_count, 0),
    [conversations]
  );

  const smsAnalysis = useMemo(() => analyzeSmsComposer(composerBody.trim()), [composerBody]);
  const smsLength = smsAnalysis.charCount;
  const smsSegments = smsAnalysis.segments;
  const canSend =
    !!selectedPatient &&
    !!composerBody.trim() &&
    smsAnalysis.encoding !== 'UNSUPPORTED' &&
    !sendMutation.isPending &&
    (!!selectedPatient.phone_number || (useCustomRecipient && !!overridePhone.trim())) &&
    selectedPatient.device_is_active;

  return (
    <div className="space-y-4 max-w-7xl h-full flex flex-col">
      {/* Page Title Bar */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-slate-200 dark:border-charcoal-700/60 flex-shrink-0">
        <div>
          <div className="flex items-center gap-2.5 flex-wrap">
            <h1 className="text-xl font-bold tracking-tight text-slate-900 dark:text-slate-100 flex items-center gap-2">
              <MessageSquare className="w-5 h-5 text-cyan-500" />
              PATIENT COMMUNICATION
            </h1>
            {totalUnreadGlobal > 0 && (
              <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-amber-500/20 text-amber-700 dark:text-amber-300 border border-amber-500/40">
                <span className="w-1.5 h-1.5 rounded-full bg-amber-500 animate-pulse" />
                {totalUnreadGlobal} Unread Incoming SMS
              </span>
            )}
          </div>
          <p className="text-slate-600 dark:text-slate-400 text-xs mt-0.5">
            Bidirectional rural GSM SMS messaging relayed via ESP32 + SIM800L GPRS telemetry nodes
          </p>
        </div>

        <button
          onClick={() => {
            refetchConversations();
            if (selectedPatientCode) refetchMessages();
          }}
          className="btn-secondary text-xs self-start sm:self-auto"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${msgsFetching ? 'animate-spin text-cyan-500' : ''}`} />
          Sync Messages
        </button>
      </div>

      {/* Main Split Communication Layout */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 flex-1 min-h-[600px]">
        {/* Left Sidebar: Patient Directory */}
        <div className="lg:col-span-4 card p-0 flex flex-col overflow-hidden max-h-[720px]">
          <div className="p-3.5 border-b border-slate-200 dark:border-charcoal-700/60 space-y-2.5">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                Patient Directory ({conversations?.length ?? 0})
              </span>
            </div>
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                className="input pl-8 py-1.5 text-xs"
                placeholder="Search name, ID, or phone…"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </div>
          </div>

          <div className="flex-1 overflow-y-auto divide-y divide-slate-200 dark:divide-charcoal-800/70">
            {convLoading ? (
              <div className="text-center py-12 text-xs text-slate-500">
                Loading patient conversations…
              </div>
            ) : !conversations?.length ? (
              <div className="text-center py-12 px-4 space-y-2">
                <User className="w-8 h-8 text-slate-400 mx-auto" />
                <div className="text-xs text-slate-500">
                  {search ? 'No matching patients found.' : 'No registered patients yet.'}
                </div>
                {!search && (
                  <Link to="/patients" className="btn-primary text-xs inline-flex">
                    Register a Patient
                  </Link>
                )}
              </div>
            ) : (
              conversations.map((c) => {
                const isSelected = c.patient_id === selectedPatientCode;
                return (
                  <button
                    key={c.patient_id}
                    type="button"
                    onClick={() => selectPatient(c.patient_id)}
                    className={`w-full text-left p-3.5 transition-colors flex flex-col gap-1.5 ${isSelected
                      ? 'bg-cyan-500/10 dark:bg-cyan-500/15 border-l-4 border-l-cyan-500'
                      : 'hover:bg-slate-50 dark:hover:bg-charcoal-800/40 border-l-4 border-l-transparent'
                      }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5">
                          <span className="font-semibold text-xs text-slate-900 dark:text-slate-100 truncate">
                            {c.full_name}
                          </span>
                          <span className="font-mono text-[10px] px-1.5 py-0.2 rounded bg-cyan-500/15 text-cyan-700 dark:text-cyan-300 border border-cyan-500/30">
                            {c.patient_id}
                          </span>
                        </div>
                        <div className="flex items-center gap-2 mt-1 text-[11px] text-slate-500 dark:text-slate-400 font-mono">
                          <span className="inline-flex items-center gap-1 truncate">
                            <Phone className="w-3 h-3 text-slate-400" />
                            {c.phone_number || 'No phone set'}
                          </span>
                          {c.phone_number && (
                            <span
                              className={`font-sans text-[10px] px-1.5 rounded ${c.phone_verified
                                ? 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400'
                                : 'bg-amber-500/15 text-amber-600 dark:text-amber-400'
                                }`}
                            >
                              {c.phone_verified ? 'Verified' : 'Unverified'}
                            </span>
                          )}
                        </div>
                      </div>

                      <div className="flex flex-col items-end gap-1 flex-shrink-0">
                        {c.unread_count > 0 && (
                          <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-amber-500 text-white shadow-sm">
                            {c.unread_count} new
                          </span>
                        )}
                        {c.last_message_at && (
                          <span className="text-[10px] text-slate-400">
                            {formatDistanceToNow(new Date(c.last_message_at), { addSuffix: true })}
                          </span>
                        )}
                      </div>
                    </div>

                    <div className="flex items-center justify-between gap-2 text-[11px]">
                      <span className="inline-flex items-center gap-1 font-mono text-[10px] text-slate-500 dark:text-slate-400">
                        <Radio
                          className={`w-3 h-3 ${c.device_is_active ? 'text-emerald-500' : 'text-slate-400'
                            }`}
                        />
                        {c.device_id ? `${c.device_id}${c.sim_phone_number ? ` · ${c.sim_phone_number}` : ''}` : 'No Device Linked'}
                      </span>
                      {c.failed_outgoing_count > 0 && (
                        <span className="text-[10px] font-semibold text-rose-500">
                          {c.failed_outgoing_count} failed
                        </span>
                      )}
                    </div>

                    {c.last_message_body && (
                      <div className="text-[11px] text-slate-600 dark:text-slate-400 truncate pt-0.5 flex items-center gap-1">
                        {c.last_message_direction === 'INCOMING' ? (
                          <ArrowDownLeft className="w-3 h-3 text-emerald-500 flex-shrink-0" />
                        ) : (
                          <ArrowUpRight className="w-3 h-3 text-cyan-500 flex-shrink-0" />
                        )}
                        <span className="truncate">{c.last_message_body}</span>
                      </div>
                    )}
                  </button>
                );
              })
            )}
          </div>
        </div>

        {/* Right Panel: Conversation History + Composer */}
        <div className="lg:col-span-8 card p-0 flex flex-col overflow-hidden max-h-[720px]">
          {!selectedPatient ? (
            <div className="flex-1 flex flex-col items-center justify-center p-8 text-center">
              <MessageSquare className="w-10 h-10 text-slate-400 mb-3" />
              <div className="text-sm font-medium text-slate-700 dark:text-slate-300">
                Select a patient to view SMS communication history
              </div>
              <p className="text-xs text-slate-500 mt-1 max-w-sm">
                Messages are relayed securely between the FastAPI server and the patient&apos;s SIM800L GSM modem over authenticated GPRS.
              </p>
            </div>
          ) : (
            <>
              {/* Conversation Header */}
              <div className="p-4 border-b border-slate-200 dark:border-charcoal-700/60 bg-slate-50/80 dark:bg-navy-950/50 space-y-3 flex-shrink-0">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2 flex-wrap">
                      <Link
                        to={`/patients/${selectedPatient.patient_id}`}
                        className="text-base font-bold text-slate-900 dark:text-slate-100 hover:text-cyan-500 transition-colors"
                      >
                        {selectedPatient.full_name}
                      </Link>
                      <span className="font-mono text-xs px-2 py-0.5 rounded bg-cyan-500/15 text-cyan-700 dark:text-cyan-300 border border-cyan-500/30">
                        {selectedPatient.patient_id}
                      </span>
                      {selectedPatient.unread_count > 0 && (
                        <span className="badge-yellow text-[11px]">
                          {selectedPatient.unread_count} Unread
                        </span>
                      )}
                    </div>

                    <div className="flex items-center gap-3 flex-wrap text-xs text-slate-600 dark:text-slate-400 mt-1.5">
                      <span className="inline-flex items-center gap-1.5 font-mono">
                        <Phone className="w-3.5 h-3.5 text-cyan-500" />
                        Patient Phone:{' '}
                        <strong className="text-slate-800 dark:text-slate-200">
                          {selectedPatient.phone_number || 'Unregistered'}
                        </strong>
                        {selectedPatient.phone_number && (
                          <span
                            className={`font-sans text-[10px] px-1.5 py-0.5 rounded font-medium inline-flex items-center gap-1 ${selectedPatient.phone_verified
                              ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30'
                              : 'bg-amber-500/15 text-amber-700 dark:text-amber-300 border border-amber-500/30'
                              }`}
                          >
                            {selectedPatient.phone_verified ? (
                              <>
                                <ShieldCheck className="w-3 h-3" />
                                Verified
                              </>
                            ) : (
                              'Unverified'
                            )}
                          </span>
                        )}
                        <button
                          type="button"
                          onClick={() => setShowPhoneModal(true)}
                          className="text-cyan-600 dark:text-cyan-400 hover:underline inline-flex items-center gap-0.5 ml-1 font-sans text-[11px]"
                        >
                          <Edit3 className="w-3 h-3" />
                          Edit
                        </button>
                        {selectedPatient.phone_number && (
                          <button
                            type="button"
                            onClick={() => setShowVerifyModal(true)}
                            className="text-emerald-600 dark:text-emerald-400 hover:underline inline-flex items-center gap-0.5 ml-1 font-sans text-[11px]"
                          >
                            <ShieldCheck className="w-3 h-3" />
                            {selectedPatient.phone_verified ? 'Manage Verification' : 'Verify Phone'}
                          </button>
                        )}
                      </span>
                      <span className="text-slate-400">·</span>
                      <span className="inline-flex items-center gap-1.5 font-mono">
                        <Smartphone className="w-3.5 h-3.5 text-emerald-500" />
                        Device:{' '}
                        <strong className="text-slate-800 dark:text-slate-200">
                          {selectedPatient.device_id || 'Unassigned'}
                        </strong>
                        {selectedPatient.sim_phone_number && (
                          <span className="text-slate-500">
                            (SIM: {selectedPatient.sim_phone_number})
                          </span>
                        )}
                      </span>
                    </div>
                  </div>

                  <div className="flex items-center gap-2 self-start sm:self-auto">
                    {(messageHistory?.unread_count ?? 0) > 0 && (
                      <button
                        type="button"
                        onClick={() => reviewAllMutation.mutate(selectedPatient.patient_id)}
                        disabled={reviewAllMutation.isPending}
                        className="btn-secondary text-xs py-1.5 px-3 text-emerald-600 dark:text-emerald-400 border-emerald-500/30"
                      >
                        <CheckCheck className="w-3.5 h-3.5" />
                        Mark All Reviewed
                      </button>
                    )}
                    <Link
                      to={`/patients/${selectedPatient.patient_id}`}
                      className="btn-secondary text-xs py-1.5 px-3"
                    >
                      Clinical Chart
                    </Link>
                  </div>
                </div>

                {/* Direction / Review Filter Tabs */}
                <div className="flex items-center gap-1.5 overflow-x-auto">
                  {(
                    [
                      { key: 'ALL', label: `All (${messageHistory?.total ?? 0})` },
                      { key: 'INCOMING', label: 'Incoming (Patient → Doctor)' },
                      { key: 'OUTGOING', label: 'Outgoing (Doctor → Patient)' },
                      { key: 'UNREAD', label: `Unread (${messageHistory?.unread_count ?? 0})` },
                    ] as const
                  ).map((tab) => (
                    <button
                      key={tab.key}
                      type="button"
                      onClick={() => setDirectionFilter(tab.key)}
                      className={`px-2.5 py-1 rounded-md text-xs font-medium whitespace-nowrap transition-colors ${directionFilter === tab.key
                        ? 'bg-cyan-500/20 text-cyan-700 dark:text-cyan-300 border border-cyan-500/40'
                        : 'text-slate-600 dark:text-slate-400 hover:bg-slate-200/70 dark:hover:bg-charcoal-800'
                        }`}
                    >
                      {tab.label}
                    </button>
                  ))}
                </div>
              </div>

              {/* Conversation Messages Feed */}
              <div className="flex-1 overflow-y-auto p-4 space-y-4 bg-slate-50/40 dark:bg-navy-950/30">
                {msgsLoading ? (
                  <div className="text-center py-12 text-xs text-slate-500">
                    Loading SMS conversation…
                  </div>
                ) : filteredMessages.length === 0 ? (
                  <div className="text-center py-12 text-xs text-slate-500">
                    No messages match this filter yet.
                  </div>
                ) : (
                  filteredMessages.map((msg) => {
                    const isIncoming = msg.direction === 'INCOMING';
                    return (
                      <div
                        key={msg.message_uid}
                        className={`flex flex-col ${isIncoming ? 'items-start' : 'items-end'
                          }`}
                      >
                        <div
                          className={`w-full max-w-xl rounded-xl p-3.5 border shadow-sm space-y-2 ${isIncoming
                            ? msg.status === 'RECEIVED'
                              ? 'bg-amber-50/80 dark:bg-navy-900 border-amber-500/40'
                              : 'bg-white dark:bg-navy-900 border-slate-200 dark:border-charcoal-700'
                            : msg.status === 'FAILED'
                              ? 'bg-rose-50/60 dark:bg-rose-950/20 border-rose-500/40'
                              : 'bg-cyan-50/60 dark:bg-cyan-950/20 border-cyan-500/30'
                            }`}
                        >
                          {/* Top Meta Bar */}
                          <div className="flex items-center justify-between gap-2 flex-wrap text-[11px]">
                            <div className="flex items-center gap-1.5 flex-wrap">
                              {isIncoming ? (
                                <span className="inline-flex items-center gap-1 font-semibold text-emerald-700 dark:text-emerald-400">
                                  <ArrowDownLeft className="w-3.5 h-3.5" />
                                  Incoming SMS · {msg.sender_phone}
                                  {msg.raw_sender_phone && msg.raw_sender_phone !== msg.sender_phone && (
                                    <span className="text-[10px] font-normal text-slate-500 font-mono">
                                      (raw: {msg.raw_sender_phone})
                                    </span>
                                  )}
                                </span>
                              ) : (
                                <span className="inline-flex items-center gap-1 font-semibold text-cyan-700 dark:text-cyan-400">
                                  <ArrowUpRight className="w-3.5 h-3.5" />
                                  Outgoing SMS · To {msg.recipient_phone}
                                </span>
                              )}

                              {isIncoming && msg.sender_phone_matches_patient === true && (
                                <span
                                  className={`px-1.5 py-0.2 rounded text-[10px] border ${msg.patient_phone_verified
                                    ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border-emerald-500/30'
                                    : 'bg-cyan-500/15 text-cyan-700 dark:text-cyan-300 border-cyan-500/30'
                                    }`}
                                >
                                  {msg.patient_phone_verified
                                    ? 'Verified Phone Match (Caller ID Advisory)'
                                    : 'Unverified Phone Match (Caller ID Advisory)'}
                                </span>
                              )}
                              {isIncoming && msg.sender_phone_matches_patient === false && (
                                <span className="px-1.5 py-0.2 rounded text-[10px] bg-amber-500/15 text-amber-700 dark:text-amber-300 border border-amber-500/30">
                                  Caller ID Mismatch (Not Strong Auth)
                                </span>
                              )}
                            </div>

                            <MessageStatusBadge message={msg} />
                          </div>

                          {/* Body */}
                          <div className="text-sm text-slate-900 dark:text-slate-100 whitespace-pre-wrap leading-relaxed">
                            {msg.body}
                          </div>

                          {/* Caller ID Trust Advisory for Incoming Patient SMS */}
                          {isIncoming && msg.caller_id_advisory && (
                            <div className="text-[10px] text-slate-500 dark:text-slate-400 bg-slate-100/70 dark:bg-navy-950/50 rounded px-2 py-1 border border-slate-200/70 dark:border-charcoal-800">
                              {msg.caller_id_advisory}
                            </div>
                          )}

                          {/* Multipart Segment Breakdown & Partial Transmission Diagnostics */}
                          {!isIncoming && (msg.total_segments ?? 1) > 1 && (
                            <div className="p-2 rounded-lg bg-slate-100/80 dark:bg-navy-950/60 border border-slate-200/80 dark:border-charcoal-800 space-y-1.5 text-[11px]">
                              <div className="flex items-center justify-between flex-wrap gap-1.5 font-mono">
                                <span className="text-slate-700 dark:text-slate-300 font-semibold">
                                  {msg.sms_encoding || 'GSM7'} · {msg.total_segments} parts
                                  {msg.concat_ref !== null && msg.concat_ref !== undefined
                                    ? ` · UDH ref=${msg.concat_ref}`
                                    : ''}
                                </span>
                                <span className="text-cyan-700 dark:text-cyan-300">
                                  Accepted: {msg.segments_accepted ?? 0}/{msg.total_segments} · +CDS Delivered: {msg.segments_delivered ?? 0}/{msg.total_segments}
                                </span>
                              </div>
                              {msg.segments && msg.segments.length > 0 && (
                                <div className="flex flex-wrap gap-1">
                                  {msg.segments.map((seg) => (
                                    <span
                                      key={seg.segment_index}
                                      title={seg.error_message || `${seg.state}${seg.sms_reference ? ` (MR ${seg.sms_reference})` : ''}`}
                                      className={`px-1.5 py-0.5 rounded font-mono text-[10px] border ${seg.state === 'DELIVERED'
                                        ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border-emerald-500/30'
                                        : seg.state === 'NETWORK_ACCEPTED'
                                          ? 'bg-cyan-500/15 text-cyan-700 dark:text-cyan-300 border-cyan-500/30'
                                          : seg.state === 'DELIVERY_UNCERTAIN'
                                            ? 'bg-orange-500/15 text-orange-700 dark:text-orange-300 border-orange-500/30'
                                            : seg.state === 'FAILED'
                                              ? 'bg-rose-500/15 text-rose-700 dark:text-rose-300 border-rose-500/30'
                                              : 'bg-slate-200/70 dark:bg-charcoal-800 text-slate-600 dark:text-slate-400 border-slate-300/60 dark:border-charcoal-700'
                                        }`}
                                    >
                                      #{seg.segment_index}: {seg.state === 'NETWORK_ACCEPTED' ? 'ACPT' : seg.state === 'DELIVERY_UNCERTAIN' ? 'UNCR' : seg.state}
                                      {seg.sms_reference ? ` (${seg.sms_reference})` : ''}
                                    </span>
                                  ))}
                                </div>
                              )}
                            </div>
                          )}

                          {/* Failure / Uncertain / Expired QUEUED Lease Recovery */}
                          {(msg.status === 'FAILED' ||
                            msg.status === 'DELIVERY_UNCERTAIN' ||
                            (msg.status === 'QUEUED' &&
                              msg.lease_expires_at &&
                              new Date(msg.lease_expires_at).getTime() <= Date.now())) && (
                              <div
                                className={`p-2 rounded-lg border text-[11px] flex flex-col gap-2 ${msg.status === 'FAILED'
                                  ? 'bg-rose-500/10 border-rose-500/30 text-rose-600 dark:text-rose-300'
                                  : 'bg-orange-500/10 border-orange-500/30 text-orange-700 dark:text-orange-300'
                                  }`}
                              >
                                <div className="flex items-center justify-between gap-2">
                                  <div>
                                    <span className="font-mono font-semibold">
                                      [
                                      {msg.error_code ||
                                        (msg.status === 'QUEUED'
                                          ? 'LEASE_EXPIRED'
                                          : msg.status === 'DELIVERY_UNCERTAIN'
                                            ? 'POWER_OR_LINK_LOST'
                                            : msg.has_partial_transmission
                                              ? 'PARTIAL_TRANSMISSION'
                                              : 'MODEM_ERR')}
                                      ]
                                    </span>{' '}
                                    {msg.has_partial_transmission && (
                                      <span className="font-semibold">
                                        Partial ({msg.segments_accepted ?? 0}/{msg.total_segments ?? 1} accepted;{' '}
                                        {msg.segments_delivered ?? 0}/{msg.total_segments ?? 1} delivered;{' '}
                                        {(msg.uncertain_segments?.length ?? 0) > 0
                                          ? `uncertain part(s) ${msg.uncertain_segments?.join(',')}; `
                                          : ''}
                                        eligible retry part(s) {(msg.retry_eligible_segments ?? []).join(',') || 'none'}).{' '}
                                      </span>
                                    )}
                                    {msg.error_message ||
                                      (msg.status === 'QUEUED'
                                        ? 'Device retrieval lease expired before AT+CMGS submission. Device /resume will reclaim on reboot, or re-queue manually.'
                                        : msg.status === 'DELIVERY_UNCERTAIN'
                                          ? 'Power/link interrupted after modem submission. Confirm with patient before manual resend.'
                                          : msg.has_partial_transmission
                                            ? 'Already accepted parts are locked and will NOT be retransmitted.'
                                            : '0 parts reached carrier. Full retry will resend cleanly.')}
                                  </div>

                                  {(msg.status === 'DELIVERY_UNCERTAIN' || (msg.uncertain_segments?.length ?? 0) > 0) ? (
                                    <button
                                      type="button"
                                      onClick={() =>
                                        setUncertainRetryTarget((prev) =>
                                          prev === msg.message_uid ? null : msg.message_uid
                                        )
                                      }
                                      disabled={retryMutation.isPending}
                                      className="px-2 py-1 rounded text-white text-[11px] font-medium inline-flex items-center gap-1 flex-shrink-0 bg-orange-600 hover:bg-orange-700"
                                    >
                                      <RotateCw className="w-3 h-3" />
                                      Manual Resend
                                    </button>
                                  ) : (
                                    <button
                                      type="button"
                                      onClick={() =>
                                        retryMutation.mutate({ messageUid: msg.message_uid })
                                      }
                                      disabled={retryMutation.isPending}
                                      className={`px-2 py-1 rounded text-white text-[11px] font-medium inline-flex items-center gap-1 flex-shrink-0 ${msg.status === 'FAILED'
                                        ? 'bg-rose-600 hover:bg-rose-700'
                                        : 'bg-orange-600 hover:bg-orange-700'
                                        }`}
                                    >
                                      <RotateCw className="w-3 h-3" />
                                      {msg.status === 'FAILED'
                                        ? msg.has_partial_transmission
                                          ? 'Retry Remaining Parts'
                                          : 'Retry (0 Sent)'
                                        : 'Re-queue'}
                                    </button>
                                  )}
                                </div>

                                {uncertainRetryTarget === msg.message_uid && (
                                  <div className="p-2 rounded bg-orange-500/15 border border-orange-500/40 flex items-center justify-between gap-2 flex-wrap">
                                    <span className="text-[11px] font-medium">
                                      Confirm resend of uncertain segment(s){' '}
                                      {(msg.uncertain_segments?.length ? msg.uncertain_segments : [1]).join(', ')}? Carrier-accepted parts remain locked.
                                    </span>
                                    <div className="flex items-center gap-1.5">
                                      <button
                                        type="button"
                                        onClick={() => setUncertainRetryTarget(null)}
                                        className="px-2 py-0.5 rounded border border-orange-500/40 text-[11px]"
                                      >
                                        Cancel
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() =>
                                          retryMutation.mutate({
                                            messageUid: msg.message_uid,
                                            options: { confirm_uncertain_resend: true },
                                          })
                                        }
                                        disabled={retryMutation.isPending}
                                        className="px-2 py-0.5 rounded bg-orange-700 hover:bg-orange-800 text-white text-[11px] font-semibold"
                                      >
                                        Confirm & Queue Uncertain Resend
                                      </button>
                                    </div>
                                  </div>
                                )}
                              </div>
                            )}

                          {/* Timestamps & Actions Footer */}
                          <div className="pt-2 border-t border-slate-200/70 dark:border-charcoal-700/60 flex items-center justify-between gap-2 flex-wrap text-[10px] text-slate-500 dark:text-slate-400">
                            <div className="flex items-center gap-2.5 flex-wrap font-mono">
                              <span>ID: {msg.message_uid}</span>
                              <span>
                                Created: {format(new Date(msg.created_at), 'MM/dd HH:mm:ss')}
                              </span>
                              {msg.device_acknowledged_at && !isIncoming && (
                                <span>
                                  ESP32 Ack: {format(new Date(msg.device_acknowledged_at), 'HH:mm:ss')}
                                </span>
                              )}
                              {msg.network_accepted_at && (
                                <span className="text-cyan-600 dark:text-cyan-400">
                                  SMSC +CMGS: {format(new Date(msg.network_accepted_at), 'HH:mm:ss')}
                                  {msg.sms_reference ? ` (ref ${msg.sms_reference})` : ''}
                                </span>
                              )}
                              {msg.delivered_at && (
                                <span className="text-emerald-600 dark:text-emerald-400 font-semibold">
                                  Delivered (+CDS): {format(new Date(msg.delivered_at), 'HH:mm:ss')}
                                </span>
                              )}
                              {msg.received_at && isIncoming && (
                                <span>
                                  Received: {format(new Date(msg.received_at), 'MM/dd HH:mm:ss')}
                                </span>
                              )}
                              {msg.reviewed_at && (
                                <span className="text-emerald-600 dark:text-emerald-400">
                                  Reviewed: {format(new Date(msg.reviewed_at), 'HH:mm:ss')}
                                  {msg.reviewed_by_doctor_name ? ` (${msg.reviewed_by_doctor_name})` : ''}
                                </span>
                              )}
                            </div>

                            {isIncoming && msg.status === 'RECEIVED' && (
                              <button
                                type="button"
                                onClick={() => reviewSingleMutation.mutate(msg.message_uid)}
                                disabled={reviewSingleMutation.isPending}
                                className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-emerald-600 hover:bg-emerald-700 text-white text-[11px] font-medium transition-colors"
                              >
                                <CheckCheck className="w-3 h-3" />
                                Mark Reviewed
                              </button>
                            )}
                          </div>
                        </div>
                      </div>
                    );
                  })
                )}
                <div ref={feedBottomRef} />
              </div>

              {/* Message Composer Footer */}
              <div className="p-4 border-t border-slate-200 dark:border-charcoal-700/60 bg-white dark:bg-navy-900/95 space-y-3 flex-shrink-0">
                {/* Hardware / Phone Prerequisite Notices */}
                {!selectedPatient.device_is_active && (
                  <div className="p-2.5 rounded-lg bg-rose-500/10 border border-rose-500/30 text-xs text-rose-600 dark:text-rose-300 flex items-center justify-between gap-2">
                    <span className="flex items-center gap-2">
                      <ShieldAlert className="w-4 h-4 flex-shrink-0" />
                      No active ESP32 + SIM800L device is assigned to {selectedPatient.patient_id}. Assign a device first to queue SMS.
                    </span>
                    <Link to="/devices" className="underline font-semibold flex-shrink-0">
                      Device Registry
                    </Link>
                  </div>
                )}

                {!selectedPatient.phone_number && !useCustomRecipient && (
                  <div className="p-2.5 rounded-lg bg-amber-500/10 border border-amber-500/30 text-xs text-amber-700 dark:text-amber-300 flex items-center justify-between gap-2">
                    <span className="flex items-center gap-2">
                      <AlertTriangle className="w-4 h-4 flex-shrink-0" />
                      Patient has no registered phone number. Set their mobile number before sending SMS.
                    </span>
                    <button
                      type="button"
                      onClick={() => setShowPhoneModal(true)}
                      className="underline font-semibold flex-shrink-0"
                    >
                      Add Phone Number
                    </button>
                  </div>
                )}

                {selectedPatient.phone_number && !selectedPatient.phone_verified && !useCustomRecipient && (
                  <div className="p-2.5 rounded-lg bg-amber-500/10 border border-amber-500/30 text-xs text-amber-700 dark:text-amber-300 flex items-center justify-between gap-2">
                    <span className="flex items-center gap-2">
                      <AlertTriangle className="w-4 h-4 flex-shrink-0" />
                      Registered phone {selectedPatient.phone_number} is UNVERIFIED. Verify via clinic check or SMS OTP to confirm reachability.
                    </span>
                    <button
                      type="button"
                      onClick={() => setShowVerifyModal(true)}
                      className="underline font-semibold flex-shrink-0"
                    >
                      Verify Now
                    </button>
                  </div>
                )}

                {sendError && (
                  <div className="p-2.5 rounded-lg bg-rose-500/10 border border-rose-500/30 text-xs text-rose-600 dark:text-rose-300 flex items-center gap-2">
                    <AlertTriangle className="w-4 h-4 flex-shrink-0" />
                    <span>{sendError}</span>
                  </div>
                )}

                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (canSend) sendMutation.mutate();
                  }}
                  className="space-y-2.5"
                >
                  <div className="flex items-center justify-between gap-2 flex-wrap text-xs">
                    <div className="flex items-center gap-2">
                      <span className="text-slate-500 dark:text-slate-400">
                        Recipient:{' '}
                        <span className="font-mono text-slate-800 dark:text-slate-200 font-semibold">
                          {useCustomRecipient
                            ? overridePhone || 'Custom number'
                            : selectedPatient.phone_number || 'None'}
                        </span>
                      </span>
                      <button
                        type="button"
                        onClick={() => setUseCustomRecipient((v) => !v)}
                        className="text-[11px] text-cyan-600 dark:text-cyan-400 hover:underline"
                      >
                        {useCustomRecipient ? 'Use Registered Phone' : 'Use Alternate Number'}
                      </button>
                    </div>
                    <span
                      className={`font-mono text-[11px] ${smsAnalysis.encoding === 'UNSUPPORTED'
                        ? 'text-rose-600 dark:text-rose-400 font-semibold'
                        : 'text-slate-500'
                        }`}
                    >
                      {smsAnalysis.encoding === 'UNSUPPORTED'
                        ? `Unsupported character (${smsAnalysis.unsupportedChar}): standard GSM UCS-2 allows BMP only (incl. Bangla)`
                        : `${smsLength} / 1600 chars · ${smsAnalysis.encoding} (${smsAnalysis.units} units) · ${smsSegments} PDU segment${smsSegments !== 1 ? 's' : ''}`}
                    </span>
                  </div>

                  {useCustomRecipient && (
                    <input
                      className="input py-1.5 text-xs font-mono"
                      placeholder="Enter recipient phone number (e.g. +8801712345678)"
                      value={overridePhone}
                      onChange={(e) => setOverridePhone(e.target.value)}
                    />
                  )}

                  <div className="flex gap-2.5 items-end">
                    <textarea
                      className="input flex-1 h-20 resize-none text-sm"
                      placeholder={`Write SMS instructions to ${selectedPatient.full_name} (queued for ${selectedPatient.device_id || 'ESP32'})…`}
                      value={composerBody}
                      maxLength={1600}
                      onChange={(e) => {
                        setComposerBody(e.target.value);
                        setIdempotencyKey(generateIdempotencyKey());
                      }}
                    />
                    <button
                      type="submit"
                      disabled={!canSend}
                      className="btn-primary h-11 px-5 text-xs flex-shrink-0"
                    >
                      <Send className="w-4 h-4" />
                      {sendMutation.isPending ? 'Queuing…' : 'Send SMS'}
                    </button>
                  </div>
                </form>
              </div>
            </>
          )}
        </div>
      </div>

      {showPhoneModal && selectedPatient && (
        <EditPatientPhoneModal
          patient={selectedPatient}
          onClose={() => setShowPhoneModal(false)}
        />
      )}

      {showVerifyModal && selectedPatient && (
        <VerifyPhoneModal
          patient={selectedPatient}
          onClose={() => setShowVerifyModal(false)}
        />
      )}
    </div>
  );
}
