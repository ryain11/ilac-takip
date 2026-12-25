import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';

import { api, ApiError } from './api';
import {
  analyzeLocally,
  DEMO_ALERTS,
  DEMO_MEDICATIONS,
  DEMO_PATIENT,
  DEMO_SCHEDULES,
  demoSummary,
} from './demo';
import { localDateKey, todayDoses } from './schedule';
import type {
  AdherenceSummary,
  Alert,
  AnalyzeInput,
  AnalyzeResult,
  IntakeLog,
  Medication,
  Patient,
  Schedule,
} from './types';

interface AppContextValue {
  loading: boolean;
  refreshing: boolean;
  demoMode: boolean;
  offline: boolean;
  error: string | null;
  patient: Patient | null;
  medications: Medication[];
  schedules: Schedule[];
  intakes: IntakeLog[];
  alerts: Alert[];
  summary: AdherenceSummary;
  selectedScheduleId: number | null;
  setSelectedScheduleId: (id: number | null) => void;
  selectedDoseKey: string | null;
  setSelectedDoseKey: (key: string | null) => void;
  refresh: () => Promise<void>;
  analyze: (input: AnalyzeInput) => Promise<AnalyzeResult>;
  confirmIntake: (params: {
    result: AnalyzeResult;
    scheduleId?: number | null;
    scheduledFor?: string | null;
  }) => Promise<void>;
  clearError: () => void;
}

const AppContext = createContext<AppContextValue | null>(null);

const EMPTY_SUMMARY: AdherenceSummary = {
  patient_id: 0,
  start_date: null,
  end_date: null,
  total_logs: 0,
  by_status: { taken: 0, skipped: 0, missed: 0, pending: 0 },
  adherence_rate: null,
};

function messageOf(error: unknown) {
  if (error instanceof Error) return error.message;
  return 'Beklenmeyen bir hata oluştu.';
}

export function AppProvider({ children }: { children: React.ReactNode }) {
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [demoMode, setDemoMode] = useState(false);
  const [offline, setOffline] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [patient, setPatient] = useState<Patient | null>(null);
  const [medications, setMedications] = useState<Medication[]>([]);
  const [schedules, setSchedules] = useState<Schedule[]>([]);
  const [intakes, setIntakes] = useState<IntakeLog[]>([]);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [summary, setSummary] = useState<AdherenceSummary>(EMPTY_SUMMARY);
  const [selectedScheduleId, setSelectedScheduleId] = useState<number | null>(null);
  const [selectedDoseKey, setSelectedDoseKey] = useState<string | null>(null);

  // Once real data has loaded, never swap it for the synthetic demo data.
  const hasServerData = useRef(false);

  const loadDemo = useCallback(() => {
    setDemoMode(true);
    setPatient(DEMO_PATIENT);
    setMedications(DEMO_MEDICATIONS);
    setSchedules(DEMO_SCHEDULES);
    setIntakes([]);
    setAlerts(DEMO_ALERTS);
    setSummary(demoSummary([]));
    setSelectedScheduleId(null);
    setSelectedDoseKey(null);
  }, []);

  const refresh = useCallback(async () => {
    setRefreshing(true);
    try {
      const patients = await api.patients();
      const firstPatient = patients[0];
      if (!firstPatient) throw new Error('Sunucuda hasta kaydı bulunamadı.');
      const [meds, patientSchedules, patientSummary, patientIntakes, patientAlerts] =
        await Promise.all([
          api.medications(),
          api.schedules(firstPatient.id),
          api.summary(firstPatient.id),
          api.intakes(firstPatient.id),
          api.alerts(firstPatient.id),
        ]);
      setPatient(firstPatient);
      setMedications(meds);
      setSchedules(patientSchedules);
      setIntakes(patientIntakes);
      setAlerts(patientAlerts);
      setSummary(patientSummary);
      hasServerData.current = true;
      setDemoMode(false);
      setOffline(false);
      setError(null);
    } catch (err) {
      setOffline(true);
      if (hasServerData.current) {
        setError(`Sunucuya ulaşılamadı, son alınan veriler gösteriliyor. (${messageOf(err)})`);
      } else {
        loadDemo();
        setError(
          `Sunucuya bağlanılamadı, demo verileri gösteriliyor. (${messageOf(err)})`,
        );
      }
    } finally {
      setRefreshing(false);
      setLoading(false);
    }
  }, [loadDemo]);

  useEffect(() => {
    const timer = setTimeout(() => {
      void refresh();
    }, 0);
    return () => clearTimeout(timer);
  }, [refresh]);

  const reloadSecondary = useCallback(async (patientId: number) => {
    const [nextIntakes, nextSummary, nextAlerts] = await Promise.all([
      api.intakes(patientId),
      api.summary(patientId),
      api.alerts(patientId),
    ]);
    setIntakes(nextIntakes);
    setSummary(nextSummary);
    setAlerts(nextAlerts);
  }, []);

  const analyze = useCallback(
    async (input: AnalyzeInput): Promise<AnalyzeResult> => {
      setError(null);
      const patientId = input.patient_id ?? patient?.id ?? null;
      // A real patient's medication is never checked against the demo catalog.
      if (!demoMode) {
        const result = await api.analyze({ ...input, patient_id: patientId });
        if (patientId !== null) {
          await reloadSecondary(patientId).catch(() => {});
        }
        return result;
      }

      // Demo mode: analyze against the synthetic catalog.
      const localResult = analyzeLocally(input);
      if (localResult.decision === 'mismatch' && patientId !== null) {
        const expected = medications.find((m) => m.id === localResult.expected_medication_id);
        const detected = localResult.best_candidate;
        const alertId = -Date.now();
        const localAlert: Alert = {
          id: alertId,
          patient_id: patientId,
          analysis_event_id: localResult.event_id,
          alert_type: 'wrong_medication',
          status: 'pending',
          message_tr: `Yanlış ilaç uyarısı: Beklenen ilaç '${expected?.name ?? 'bilinmiyor'}'. Algılanan ilaç '${detected?.name ?? 'bilinmiyor'}'.`,
          created_at: new Date().toISOString(),
          sent_at: null,
        };
        localResult.alert_id = alertId;
        setAlerts((previous) => [localAlert, ...previous]);
      }
      return localResult;
    },
    [demoMode, medications, patient?.id, reloadSecondary],
  );

  const confirmIntake = useCallback(
    async ({
      result,
      scheduleId,
      scheduledFor,
    }: {
      result: AnalyzeResult;
      scheduleId?: number | null;
      scheduledFor?: string | null;
    }) => {
      const patientId = patient?.id;
      if (patientId === undefined) throw new Error('Hasta kaydı bulunamadı.');
      const medicationId = result.best_candidate?.medication_id ?? null;
      const schedule = schedules.find((item) => item.id === scheduleId);
      const doseTime = scheduledFor?.slice(11, 16) ?? '';
      const plannedToday = Boolean(
        schedule && todayDoses([schedule]).some((dose) => dose.time === doseTime),
      );
      if (!schedule || !plannedToday || schedule.medication_id !== medicationId) {
        throw new Error('Bu ilaç bugün için planlı değil. Kayıt yapılmadı.');
      }
      const when = scheduledFor ?? null;

      const isLocalResult =
        result.engine_version === 'demo-local' || (result.event_id ?? 0) <= 0;

      // With a real server, a failed save must surface instead of looking saved.
      if (!demoMode) {
        if (isLocalResult) {
          throw new Error('Bu sonuç demo verilerine ait. Lütfen ilacı tekrar kontrol edin.');
        }
        try {
          const response = await api.recordIntake({
            patient_id: patientId,
            status: 'taken',
            medication_id: medicationId,
            schedule_id: scheduleId ?? null,
            analysis_event_id: result.event_id,
            scheduled_for: when,
            confirmed_by_user: true,
          });
          // Saved on the server: keep it locally even if the refresh below fails.
          if (response.intake) {
            const saved = response.intake;
            setIntakes((previous) => [saved, ...previous.filter((item) => item.id !== saved.id)]);
          }
        } catch (err) {
          if (err instanceof ApiError && err.status === 409) {
            await reloadSecondary(patientId).catch(() => {});
          }
          throw err;
        }
        await reloadSecondary(patientId).catch(() => {});
        return;
      }

      const next: IntakeLog[] = [
        {
          id: -Date.now(),
          patient_id: patientId,
          schedule_id: scheduleId ?? null,
          medication_id: medicationId,
          analysis_event_id: isLocalResult ? null : result.event_id,
          scheduled_for: when,
          status: 'taken',
          confirmed_by_user: 1,
          confirmed_at: new Date().toISOString(),
          notes: null,
          created_at: new Date().toISOString(),
        },
        ...intakes,
      ];
      setIntakes(next);
      setSummary(demoSummary(next));
    },
    [demoMode, intakes, patient?.id, reloadSecondary, schedules],
  );

  const value = useMemo<AppContextValue>(
    () => ({
      loading,
      refreshing,
      demoMode,
      offline,
      error,
      patient,
      medications,
      schedules,
      intakes,
      alerts,
      summary,
      selectedScheduleId,
      setSelectedScheduleId,
      selectedDoseKey,
      setSelectedDoseKey,
      refresh,
      analyze,
      confirmIntake,
      clearError: () => setError(null),
    }),
    [
      alerts,
      analyze,
      confirmIntake,
      demoMode,
      error,
      intakes,
      loading,
      offline,
      medications,
      patient,
      refresh,
      refreshing,
      schedules,
      selectedDoseKey,
      selectedScheduleId,
      summary,
    ],
  );

  return <AppContext.Provider value={value}>{children}</AppContext.Provider>;
}

export function useApp() {
  const context = useContext(AppContext);
  if (!context) throw new Error('useApp must be used inside AppProvider');
  return context;
}

export function todayLabel() {
  return localDateKey();
}
