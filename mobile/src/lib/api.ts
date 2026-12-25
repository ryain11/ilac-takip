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

const API_KEY = process.env.EXPO_PUBLIC_API_KEY?.trim() || null;

export class ApiError extends Error {
  status?: number;
  code?: string;
  serverMessage?: string;
  constructor(message: string, status?: number, code?: string, serverMessage?: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.serverMessage = serverMessage;
  }
}

const CODE_MESSAGES: Record<string, string> = {
  duplicate_dose: 'Bu doz zaten alındı olarak kaydedilmiş. İlacı tekrar almayın.',
  analysis_already_used:
    'Bu tarama sonucu zaten kaydedildi. İlacı tekrar almayın, yeniden tarayın.',
  unauthorized: 'Uygulama yetkilendirilemedi. Uygulama ayarlarındaki anahtarı kontrol edin.',
  forbidden: 'Bu hasta için işlem yetkiniz yok.',
};

const STATUS_MESSAGES: Record<number, string> = {
  400: 'Gönderilen bilgilerde hata var. Lütfen tekrar deneyin.',
  401: 'Uygulama yetkilendirilemedi. Uygulama ayarlarındaki anahtarı kontrol edin.',
  403: 'Bu hasta için işlem yetkiniz yok.',
  404: 'Kayıt bulunamadı.',
  409: 'Bu kayıt zaten var. İlacı tekrar almayın.',
};

function errorMessageFor(status: number, code?: string) {
  if (code && CODE_MESSAGES[code]) return CODE_MESSAGES[code];
  if (STATUS_MESSAGES[status]) return STATUS_MESSAGES[status];
  if (status >= 500) return 'Sunucu hatası oluştu. Lütfen daha sonra tekrar deneyin.';
  return 'İşlem tamamlanamadı. Lütfen tekrar deneyin.';
}

async function request<T>(
  path: string,
  options: { method?: string; body?: unknown; timeoutMs?: number } = {},
): Promise<T> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), options.timeoutMs ?? 5000);
  const headers: Record<string, string> = {};
  if (options.body !== undefined) headers['Content-Type'] = 'application/json';
  if (API_KEY) headers.Authorization = `Bearer ${API_KEY}`;
  try {
    const response = await fetch(`${API_URL}${path}`, {
      method: options.method ?? 'GET',
      headers,
      body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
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
      const body = payload && typeof payload === 'object' ? payload : null;
      const code =
        body && 'code' in body && typeof body.code === 'string' ? body.code : undefined;
      const serverMessage =
        body && 'error' in body && typeof body.error === 'string' ? body.error : undefined;
      throw new ApiError(
        errorMessageFor(response.status, code),
        response.status,
        code,
        serverMessage,
      );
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
