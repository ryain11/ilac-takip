import type { DoseItem, IntakeLog, Schedule } from './types';

export function localDateKey(date: Date = new Date()) {
  const y = date.getFullYear();
  const m = `${date.getMonth() + 1}`.padStart(2, '0');
  const d = `${date.getDate()}`.padStart(2, '0');
  return `${y}-${m}-${d}`;
}

export function isoWeekday(date: Date = new Date()) {
  const day = date.getDay();
  return day === 0 ? 7 : day;
}

export function currentMinutes(date: Date = new Date()) {
  return date.getHours() * 60 + date.getMinutes();
}

export function timeToMinutes(time: string) {
  const [hours, minutes] = time.split(':').map(Number);
  return (hours || 0) * 60 + (minutes || 0);
}

export function formatTurkishDate(date: Date = new Date()) {
  return date.toLocaleDateString('tr-TR', {
    weekday: 'long',
    day: 'numeric',
    month: 'long',
    year: 'numeric',
  });
}

export function formatDateTime(value: string | null | undefined) {
  if (!value) return '';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString('tr-TR', {
    day: '2-digit',
    month: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export function todayDoses(schedules: Schedule[], date: Date = new Date()): DoseItem[] {
  const weekday = isoWeekday(date);
  const today = localDateKey(date);
  const doses: DoseItem[] = [];
  for (const schedule of schedules) {
    if (!schedule.is_active) continue;
    if (schedule.start_date && schedule.start_date > today) continue;
    if (schedule.end_date && schedule.end_date < today) continue;
    if (
      schedule.days_of_week &&
      schedule.days_of_week.length > 0 &&
      !schedule.days_of_week.includes(weekday)
    ) {
      continue;
    }
    const medication = schedule.medication;
    if (!medication) continue;
    for (const time of schedule.times_of_day) {
      doses.push({
        key: `${schedule.id}-${time}`,
        time,
        schedule,
        medication,
      });
    }
  }
  return doses.sort((a, b) => timeToMinutes(a.time) - timeToMinutes(b.time));
}

export function isDoseTaken(dose: DoseItem, intakes: IntakeLog[], date: Date = new Date()) {
  const today = localDateKey(date);
  return intakes.some((intake) => {
    if (intake.status !== 'taken' || intake.schedule_id !== dose.schedule.id) return false;
    const stamp = intake.scheduled_for || intake.created_at;
    if (!stamp.startsWith(today)) return false;
    const timePart = intake.scheduled_for?.slice(11, 16);
    return !timePart || timePart === dose.time;
  });
}

export const DUE_WINDOW_MINUTES = 60;

export function nextDose(
  doses: DoseItem[],
  intakes: IntakeLog[],
  date: Date = new Date(),
): DoseItem | null {
  const now = currentMinutes(date);
  return (
    doses.find(
      (dose) => timeToMinutes(dose.time) >= now && !isDoseTaken(dose, intakes, date),
    ) ?? null
  );
}

export function dueDose(
  doses: DoseItem[],
  intakes: IntakeLog[],
  date: Date = new Date(),
): DoseItem | null {
  const now = currentMinutes(date);
  return (
    doses.find((dose) => {
      const time = timeToMinutes(dose.time);
      return (
        time <= now &&
        now < time + DUE_WINDOW_MINUTES &&
        !isDoseTaken(dose, intakes, date)
      );
    }) ?? null
  );
}

export function nearestDose(
  doses: DoseItem[],
  date: Date = new Date(),
): DoseItem | null {
  const now = currentMinutes(date);
  let best: DoseItem | null = null;
  let bestDistance = Infinity;
  for (const dose of doses) {
    const distance = Math.abs(timeToMinutes(dose.time) - now);
    if (distance < bestDistance) {
      best = dose;
      bestDistance = distance;
    }
  }
  return best;
}

export function scanDose(
  doses: DoseItem[],
  intakes: IntakeLog[],
  selection: { doseKey: string | null; scheduleId: number | null },
  date: Date = new Date(),
): DoseItem | null {
  const open = doses.filter((dose) => !isDoseTaken(dose, intakes, date));
  if (selection.doseKey) {
    const explicit = open.find((dose) => dose.key === selection.doseKey);
    if (explicit) return explicit;
  } else if (selection.scheduleId !== null) {
    return nearestDose(
      open.filter((dose) => dose.schedule.id === selection.scheduleId),
      date,
    );
  }
  return nearestDose(open, date);
}

export function scheduledForToday(time: string, date: Date = new Date()) {
  return `${localDateKey(date)}T${time}:00`;
}
