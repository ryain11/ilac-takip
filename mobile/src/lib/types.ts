export type Decision = 'match' | 'mismatch' | 'uncertain' | 'unknown';

export interface Medication {
  id: number;
  name: string;
  normalized_name?: string;
  active_ingredient: string;
  dosage_strength: string;
  pharmaceutical_form: string;
  manufacturer: string;
  usage_instructions_tr: string;
  is_active?: number;
  created_at?: string;
  updated_at?: string;
}

export interface Caregiver {
  id: number;
  full_name: string;
  phone?: string | null;
  email?: string | null;
  relationship?: string;
  is_active?: number;
}

export interface Patient {
  id: number;
  full_name: string;
  birth_date?: string | null;
  notes?: string | null;
  caregivers?: Caregiver[];
}

export interface Schedule {
  id: number;
  patient_id: number;
  medication_id: number;
  dose_amount: string;
  times_of_day: string[];
  days_of_week: number[] | null;
  start_date: string;
  end_date?: string | null;
  is_active: number;
  medication?: Medication | null;
}

export interface Candidate {
  medication_id: number;
  name: string;
  score: number;
  name_score: number;
  ingredient_score: number;
  strength_conflict: boolean;
  reasons: string[];
}

export interface AnalyzeResult {
  decision: Decision;
  confidence: number;
  approval_allowed: boolean;
  matches_expected: boolean | null;
  best_candidate: Candidate | null;
  candidates: Candidate[];
  expected_medication_id: number | null;
  reasons: string[];
  normalized_ocr_text: string;
  barcode: string | null;
  ocr_text: string | null;
  ocr_confidence: number | null;
  image_ref: string | null;
  source: string;
  engine_version: string;
  event_id: number | null;
  alert_id: number | null;
}

export interface AnalyzeInput {
  patient_id?: number | null;
  text?: string;
  barcode?: string;
  image_base64?: string;
  ocr_confidence?: number;
  expected_medication_id?: number | null;
  also_due_medication_ids?: number[];
}

export type IntakeStatus = 'taken' | 'skipped' | 'missed' | 'pending';

export interface IntakeLog {
  id: number;
  patient_id: number;
  schedule_id: number | null;
  medication_id: number | null;
  analysis_event_id: number | null;
  scheduled_for: string | null;
  status: IntakeStatus;
  confirmed_by_user: number;
  confirmed_at: string | null;
  notes: string | null;
  created_at: string;
}

export type AlertType =
  | 'wrong_medication'
  | 'uncertain_recognition'
  | 'missed_dose';

export interface Alert {
  id: number;
  patient_id: number;
  analysis_event_id: number | null;
  alert_type: AlertType;
  status: 'pending' | 'sent' | 'failed' | 'cancelled';
  message_tr: string;
  created_at: string;
  sent_at: string | null;
}

export interface AdherenceSummary {
  patient_id: number;
  start_date: string | null;
  end_date: string | null;
  total_logs: number;
  by_status: Record<IntakeStatus, number>;
  adherence_rate: number | null;
}

export interface DoseItem {
  key: string;
  time: string;
  schedule: Schedule;
  medication: Medication;
}
