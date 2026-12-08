// Auth
export interface LoginRequest {
  username: string;
  password: string;
}
export interface PatientLoginRequest {
  patient_id: string;
  pin: string;
}
export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  role?: 'admin' | 'patient';
  patient_id?: string | null;
}
export interface DoctorUser {
  id: number;
  username: string;
  email: string | null;
  full_name: string | null;
  is_active: boolean;
  is_admin: boolean;
  last_login: string | null;
  created_at: string;
}

export interface LatestVitalSnapshot {
  heart_rate_bpm: number | null;
  spo2_percent: number | null;
  temperature_c: number | null;
  recorded_at: string;
  created_at: string;
  is_simulated: boolean;
}

// Patient
export interface Patient {
  id: number;
  patient_id: string;
  full_name: string;
  age: number | null;
  phone_number: string | null;
  phone_verified?: boolean;
  phone_verified_at?: string | null;
  phone_verified_by?: string | null;
  phone_verification_method?: string | null;
  phone_verification_requested_at?: string | null;
  phone_verification_expires_at?: string | null;
  notes: string | null;
  is_archived: boolean;
  has_portal_pin?: boolean;
  latest_vital?: LatestVitalSnapshot | null;
  created_at: string;
  updated_at: string;
  device?: Device | null;
}

export interface PatientPhoneVerifyPayload {
  method: 'manual_clinic_check' | 'otp_confirmed';
  verification_code?: string;
}

export interface PatientPhoneVerificationResponse {
  patient_id: string;
  phone_number: string | null;
  phone_verified: boolean;
  phone_verified_at: string | null;
  phone_verified_by: string | null;
  phone_verification_method: string | null;
  verification_message_uid?: string | null;
  expires_at?: string | null;
  advisory_note: string;
}
export interface PatientCreate {
  patient_id: string;
  full_name: string;
  age?: number;
  phone_number?: string;
  notes?: string;
  portal_pin?: string;
}
export interface PatientUpdate {
  full_name?: string;
  age?: number;
  phone_number?: string | null;
  notes?: string;
  is_archived?: boolean;
  portal_pin?: string;
}

// Device
export interface Device {
  id: number;
  device_id: string;
  description: string | null;
  sim_phone_number: string | null;
  patient_id: number | null;
  is_active: boolean;
  api_key_prefix?: string | null;
  api_key_revoked_at?: string | null;
  last_seen: string | null;
  last_batch_id: string | null;
  firmware_version: string | null;
  created_at: string;
  plain_api_key?: string;
}
export interface DeviceCreate {
  device_id: string;
  description?: string;
  sim_phone_number?: string;
  patient_id?: number;
}
export interface DeviceUpdate {
  description?: string;
  sim_phone_number?: string | null;
  patient_id?: number | null;
  is_active?: boolean;
}
export interface DeviceKeyRotateResponse {
  device_id: string;
  api_key_prefix: string;
  plain_api_key: string;
  rotated_at: string;
}
export interface DeviceKeyRevokeResponse {
  device_id: string;
  is_revoked: boolean;
  revoked_at: string;
  message: string;
}

// ECG
export interface ECGSession {
  id: number;
  session_id: string;
  recording_id?: string;
  patient_id: number;
  patient_code?: string;
  patient_name?: string;
  device_id: number;
  device_code?: string;
  started_at: string;
  recorded_at?: string;
  ended_at: string | null;
  sampling_rate_hz: number;
  unit: string;
  ecg_unit?: string;
  status: "Recording" | "Completed" | "Interrupted" | "Incomplete";
  total_samples: number;
  sample_count?: number;
  total_batches: number;
  expected_batches: number | null;
  is_simulated: boolean;
  lead_off?: boolean;
  lead_off_count: number;
  signal_quality: string | null;
  ai_analysis_status: string;
  ai_classification?: string | null;
  ai_confidence?: number | null;
  notes: string | null;
  created_at: string;
}

// Backwards-compatible alias
export type ECGRecording = ECGSession;

export interface ECGSamplesResponse {
  recording_id: string;
  session_id?: string;
  sampling_rate_hz: number;
  ecg_unit: string;
  samples: (number | null)[];
  filtered_samples?: (number | null)[];
  time_axis?: number[];
  sample_count: number;
  duration_seconds: number;
  recorded_at: string;
  is_simulated: boolean;
  missing_sequences?: number[];
  has_gaps?: boolean;
}

// Vitals
export interface VitalReading {
  id: number;
  patient_id: number;
  device_id: number;
  batch_id: string;
  recorded_at: string;
  heart_rate_bpm: number | null;
  spo2_percent: number | null;
  temperature_c: number | null;
  is_simulated: boolean;
  created_at: string;
}

// Dashboard
export interface DashboardStats {
  total_patients: number;
  total_devices: number;
  active_devices: number;
  latest_uploads_count: number;
  recent_ecg_count: number;
  recent_events: RecentEvent[];
  ingestion_errors: number;
}
export interface RecentEvent {
  event_type: string;
  actor_type: string;
  actor_id: string | null;
  detail: string | null;
  created_at: string;
}

// Settings
export interface AppSettings {
  app_version: string;
  stale_reading_threshold_minutes: number;
  max_ecg_samples_per_batch: number;
  database_url: string;
  total_records: number;
  server_time: string;
}

// API response wrappers
export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
}

export interface DoctorNote {
  id: number;
  patient_id: number;
  doctor_id: number;
  content: string;
  created_at: string;
}

// Prescriptions & Doctor-to-Patient Directives
export interface Prescription {
  id: number;
  patient_id: number;
  patient_code?: string | null;
  patient_name?: string | null;
  device_id: number | null;
  device_code?: string | null;
  doctor_id?: number | null;
  doctor_name?: string | null;
  assessment: string;
  medication: string;
  dosage: string;
  frequency: string;
  duration: string;
  instructions?: string | null;
  follow_up_date?: string | null;
  status: 'Pending' | 'Delivered' | 'Acknowledged';
  created_at: string;
  delivered_at?: string | null;
  acknowledged_at?: string | null;
  sms_queued?: boolean | null;
  sms_message_ref?: string | null;
  sms_error?: string | null;
}

export interface PrescriptionCreate {
  patient_id?: number;
  device_id?: number | null;
  assessment: string;
  medication: string;
  dosage: string;
  frequency: string;
  duration: string;
  instructions?: string;
  follow_up_date?: string;
  send_sms?: boolean;
}

// Bidirectional SMS Patient Communication
export type MessageDirection = 'INCOMING' | 'OUTGOING';

export type MessageStatus =
  | 'PENDING'
  | 'PARTIAL_RETRY'
  | 'QUEUED'
  | 'SENT_TO_MODEM'
  | 'NETWORK_ACCEPTED'
  | 'DELIVERED'
  | 'DELIVERY_UNCERTAIN'
  | 'FAILED'
  | 'RECEIVED'
  | 'READ_BY_DOCTOR';

export type SegmentStatus =
  | 'UNSENT'
  | 'MODEM_SUBMITTING'
  | 'NETWORK_ACCEPTED'
  | 'DELIVERED'
  | 'DELIVERY_UNCERTAIN'
  | 'FAILED';

export interface MessageSegment {
  id: number;
  segment_index: number;
  total_segments: number;
  encoding: 'GSM7' | 'UCS2' | string;
  concat_ref?: number | null;
  state: SegmentStatus;
  sms_reference?: string | null;
  delivery_confirmed: boolean;
  cds_status_code?: number | null;
  cds_raw_timestamp?: string | null;
  retry_count: number;
  error_code?: string | null;
  error_message?: string | null;
  submitted_at?: string | null;
  accepted_at?: string | null;
  delivered_at?: string | null;
  failed_at?: string | null;
}

export interface PatientMessage {
  id: number;
  message_uid: string;
  patient_id: number;
  patient_code?: string | null;
  patient_name?: string | null;
  device_id?: number | null;
  device_code?: string | null;
  doctor_id?: number | null;
  doctor_name?: string | null;
  reviewed_by_doctor_id?: number | null;
  reviewed_by_doctor_name?: string | null;

  direction: MessageDirection;
  body: string;
  sender_name?: string | null;
  sender_phone?: string | null;
  raw_sender_phone?: string | null;
  recipient_name?: string | null;
  recipient_phone?: string | null;

  status: MessageStatus;
  sms_reference?: string | null;
  sms_encoding?: 'GSM7' | 'UCS2' | string | null;
  concat_ref?: number | null;
  total_segments?: number;
  segments_accepted?: number;
  segments_delivered?: number;
  segments_uncertain?: number;
  segments_failed?: number;
  has_partial_acceptance?: boolean;
  has_partial_delivery?: boolean;
  has_partial_transmission?: boolean;
  retry_eligible_segments?: number[];
  uncertain_segments?: number[];
  segments?: MessageSegment[];
  delivery_confirmed: boolean;
  device_acknowledged: boolean;
  retry_count: number;
  lease_expires_at?: string | null;
  lease_token?: string | null;
  error_code?: string | null;
  error_message?: string | null;
  external_message_id?: string | null;
  sender_phone_matches_patient?: boolean | null;
  patient_phone_verified?: boolean;
  sender_trust_level?: string | null;
  caller_id_advisory?: string | null;

  created_at: string;
  updated_at: string;
  retrieved_at?: string | null;
  device_acknowledged_at?: string | null;
  sent_to_modem_at?: string | null;
  network_accepted_at?: string | null;
  delivered_at?: string | null;
  failed_at?: string | null;
  received_at?: string | null;
  reviewed_at?: string | null;
}

export interface PatientMessageCreate {
  body: string;
  recipient_phone?: string;
  device_id?: number | null;
  idempotency_key?: string;
}

export interface PaginatedMessages {
  items: PatientMessage[];
  total: number;
  unread_count: number;
  page: number;
  size: number;
}

export interface PatientConversationSummary {
  patient_db_id: number;
  patient_id: string;
  full_name: string;
  phone_number?: string | null;
  phone_verified?: boolean;
  phone_verification_method?: string | null;
  phone_verified_at?: string | null;
  device_db_id?: number | null;
  device_id?: string | null;
  sim_phone_number?: string | null;
  device_is_active: boolean;
  device_last_seen?: string | null;

  unread_count: number;
  total_messages: number;
  pending_outgoing_count: number;
  uncertain_outgoing_count?: number;
  failed_outgoing_count: number;

  last_message_uid?: string | null;
  last_message_direction?: MessageDirection | null;
  last_message_body?: string | null;
  last_message_status?: MessageStatus | null;
  last_message_at?: string | null;
}
