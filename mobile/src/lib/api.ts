import { Platform } from 'react-native';

import type {
  AdherenceSummary,
  Alert,
  AnalyzeInput,
  AnalyzeResult,
  IntakeLog,
  IntakeStatus,
  Medication,
  Patient,
  Schedule,
} from './types';

const defaultHost = Platform.OS === 'android' ? '10.0.2.2' : '127.0.0.1';

export const API_URL = (
  process.env.EXPO_PUBLIC_API_URL ?? `http://${defaultHost}:8080`
).replace(/\/$/, '');

export class ApiError extends Error {
  status?: number;
  constructor(message: string, status?: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

async function request<T>(
  path: string,
  options: { method?: string; body?: unknown; timeoutMs?: number } = {},
): Promise<T> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), options.timeoutMs ?? 5000);
  try {
    const response = await fetch(`${API_URL}${path}`, {
      method: options.method ?? 'GET',
      headers: options.body ? { 'Content-Type': 'application/json' } : undefined,
      body: options.body ? JSON.stringify(options.body) : undefined,
      signal: controller.signal,
    });
    const text = await response.text();
    let payload: unknown = null;
    if (text) {
      try {
        payload = JSON.parse(text);
      } catch {
        payload = { error: text };
      }
    }
    if (!response.ok) {
      const message =
        payload &&
        typeof payload === 'object' &&
        'error' in payload &&
        typeof payload.error === 'string'
          ? payload.error
          : `Sunucu hatası (${response.status})`;
      throw new ApiError(message, response.status);
    }
    return payload as T;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    if (error instanceof Error && error.name === 'AbortError') {
      throw new ApiError('Sunucuya ulaşılamadı (zaman aşımı).');
    }
    throw new ApiError('Sunucuya bağlanılamadı. İnternet veya yerel ağ bağlantısını kontrol edin.');
  } finally {
    clearTimeout(timeout);
  }
}

export const api = {
  health: () => request<{ status: string; schema_version: number }>('/api/health'),
  patients: () => request<Patient[]>('/api/patients'),
  medications: () => request<Medication[]>('/api/medications'),
  schedules: (patientId: number) =>
    request<Schedule[]>(`/api/patients/${patientId}/schedules`),
  summary: (patientId: number) =>
    request<AdherenceSummary>(`/api/patients/${patientId}/summary`),
  intakes: (patientId: number, limit = 50) =>
    request<IntakeLog[]>(`/api/patients/${patientId}/intakes?limit=${limit}`),
  alerts: (patientId: number, limit = 50) =>
    request<Alert[]>(`/api/patients/${patientId}/alerts?limit=${limit}`),
  analyze: (input: AnalyzeInput) =>
    request<AnalyzeResult>('/api/analyze', {
      method: 'POST',
      body: input,
      timeoutMs: 65000,
    }),
  recordIntake: (input: {
    patient_id: number;
    status?: IntakeStatus;
    medication_id?: number | null;
    schedule_id?: number | null;
    analysis_event_id?: number | null;
    scheduled_for?: string | null;
    confirmed_by_user?: boolean;
    notes?: string | null;
  }) =>
    request<{ intake_id: number; intake: IntakeLog }>('/api/intakes', {
      method: 'POST',
      body: input,
    }),
};
