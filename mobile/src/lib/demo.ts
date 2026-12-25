import type {
  AdherenceSummary,
  Alert,
  AnalyzeInput,
  AnalyzeResult,
  Candidate,
  IntakeLog,
  Medication,
  Patient,
  Schedule,
} from './types';

export const DEMO_MEDICATIONS: Medication[] = [
  {
    id: 1,
    name: 'Ağrıkes 500 mg Tablet',
    active_ingredient: 'Parasetamol',
    dosage_strength: '500 mg',
    pharmaceutical_form: 'Tablet',
    manufacturer: 'Örnek İlaç A.Ş.',
    usage_instructions_tr:
      'Örnek kayıt: Ağrı ve ateş için doktorunuzun önerdiği dozda kullanılır.',
  },
  {
    id: 2,
    name: 'ŞekerDenge 10 mg Tablet',
    active_ingredient: 'Metformin',
    dosage_strength: '10 mg',
    pharmaceutical_form: 'Tablet',
    manufacturer: 'Örnek İlaç B.Ş.',
    usage_instructions_tr:
      'Örnek kayıt: Doktorunuzun önerdiği şekilde, yemeklerle birlikte kullanılır.',
  },
  {
    id: 3,
    name: 'TansiyonKor 5 mg Film Tablet',
    active_ingredient: 'Amlodipin',
    dosage_strength: '5 mg',
    pharmaceutical_form: 'Film Tablet',
    manufacturer: 'Örnek İlaç C.Ş.',
    usage_instructions_tr:
      'Örnek kayıt: Tansiyon takibi için doktorunuzun önerdiği saatte kullanılır.',
  },
  {
    id: 4,
    name: 'ÖksürükŞurubu 100 ml Şurup',
    active_ingredient: 'Dekstrometorfan',
    dosage_strength: '100 ml',
    pharmaceutical_form: 'Şurup',
    manufacturer: 'Örnek İlaç D.Ş.',
    usage_instructions_tr:
      'Örnek kayıt: Öksürük için doktorunuzun önerdiği ölçüde kullanılır.',
  },
];

export const DEMO_PATIENT: Patient = {
  id: 1,
  full_name: 'Ayşe Yılmaz',
  birth_date: '1950-04-12',
  notes: 'Örnek hasta kaydı',
  caregivers: [
    {
      id: 1,
      full_name: 'Mehmet Yılmaz',
      phone: '+900000000001',
      email: 'ornek@example.invalid',
      relationship: 'oğul',
      is_active: 1,
    },
  ],
};

export const DEMO_SCHEDULES: Schedule[] = [
  {
    id: 1,
    patient_id: 1,
    medication_id: 1,
    dose_amount: '1 tablet',
    times_of_day: ['08:00', '20:00'],
    days_of_week: null,
    start_date: '2026-01-01',
    end_date: null,
    is_active: 1,
    medication: DEMO_MEDICATIONS[0],
  },
  {
    id: 2,
    patient_id: 1,
    medication_id: 2,
    dose_amount: '1 tablet',
    times_of_day: ['09:00'],
    days_of_week: null,
    start_date: '2026-01-01',
    end_date: null,
    is_active: 1,
    medication: DEMO_MEDICATIONS[1],
  },
  {
    id: 3,
    patient_id: 1,
    medication_id: 3,
    dose_amount: '1 tablet',
    times_of_day: ['09:00'],
    days_of_week: null,
    start_date: '2026-01-01',
    end_date: null,
    is_active: 1,
    medication: DEMO_MEDICATIONS[2],
  },
  {
    id: 4,
    patient_id: 1,
    medication_id: 4,
    dose_amount: '1 ölçek',
    times_of_day: ['21:00'],
    days_of_week: null,
    start_date: '2026-01-01',
    end_date: null,
    is_active: 1,
    medication: DEMO_MEDICATIONS[3],
  },
];

const DEMO_BARCODES: Record<string, number> = {
  '8690000000001': 1,
  '8690000000002': 2,
  '8690000000003': 3,
  '8690000000004': 4,
};

const TR_LOWER: Record<string, string> = {
  İ: 'i',
  I: 'i',
  ı: 'i',
  Ğ: 'g',
  ğ: 'g',
  Ü: 'u',
  ü: 'u',
  Ş: 's',
  ş: 's',
  Ö: 'o',
  ö: 'o',
  Ç: 'c',
  ç: 'c',
};

export function normalizeTurkish(value: string) {
  const replaced = value.replace(/[İIıĞğÜüŞşÖöÇç]/g, (ch) => TR_LOWER[ch] ?? ch);
  return replaced
    .toLocaleLowerCase('tr-TR')
    .replace(/,/g, '.')
    .replace(/[^a-z0-9.]+/g, ' ')
    .trim();
}

// Canonical strengths, so "0,5 g" equals "500 mg" and "2,5 mg" never equals "5 mg".
function extractStrengths(text: string): string[] {
  const matches = normalizeTurkish(text).matchAll(/(\d+(?:\.\d+)?)\s*(mcg|mg|ml|g)(?![a-z])/g);
  return Array.from(matches, ([, value, unit]) => {
    const amount = Number(value);
    if (unit === 'ml') return `ml:${amount}`;
    if (unit === 'g') return `mg:${amount * 1000}`;
    if (unit === 'mcg') return `mg:${amount / 1000}`;
    return `mg:${amount}`;
  });
}

function candidateFor(medication: Medication, score: number, strengthConflict = false): Candidate {
  return {
    medication_id: medication.id,
    name: medication.name,
    score: Math.round(score * 100) / 100,
    name_score: Math.round(score * 100) / 100,
    ingredient_score: 0,
    strength_conflict: strengthConflict,
    reasons: strengthConflict ? ['strength_conflict'] : [],
  };
}

function hasStrengthConflict(medication: Medication, textStrengths: string[]) {
  const registered = extractStrengths(medication.dosage_strength);
  return registered.length > 0 && textStrengths.some((item) => !registered.includes(item));
}

function textMatch(medication: Medication, normText: string, textStrengths: string[]) {
  const normName = normalizeTurkish(medication.name);
  const normIngredient = normalizeTurkish(medication.active_ingredient);
  let score = 0;
  let ingredientOnly = false;
  if (normText.includes(normName)) {
    score = 0.96;
  } else {
    const words = normName.split(' ').filter((w) => w.length >= 4);
    const matched = words.filter((w) => normText.includes(w));
    if (words.length > 0 && matched.length > 0) {
      score = Math.min(0.9, 0.45 + (matched.length / words.length) * 0.45);
    }
    if (normIngredient && normText.includes(normIngredient)) {
      score = Math.max(score, 0.58);
      ingredientOnly = score < 0.7;
    }
  }
  const conflict = score > 0 && hasStrengthConflict(medication, textStrengths);
  if (conflict) score = Math.min(score, 0.6);
  return { score, conflict, ingredientOnly };
}

export function analyzeLocally(input: AnalyzeInput): AnalyzeResult {
  const expectedId = input.expected_medication_id ?? null;
  const barcode = input.barcode?.trim() || null;
  const text = input.text?.trim() || null;
  const normText = text ? normalizeTurkish(text) : '';
  const textStrengths = text ? extractStrengths(text) : [];

  const matches = text
    ? DEMO_MEDICATIONS.map((medication) => ({
        medication,
        ...textMatch(medication, normText, textStrengths),
      }))
        .filter((match) => match.score > 0)
        .sort((a, b) => b.score - a.score)
    : [];
  let candidates = matches.map((m) => candidateFor(m.medication, m.score, m.conflict));

  const barcodeMedication = barcode
    ? DEMO_MEDICATIONS.find((m) => m.id === DEMO_BARCODES[barcode])
    : undefined;

  const problems: string[] = [];
  if (barcodeMedication) {
    const conflict = hasStrengthConflict(barcodeMedication, textStrengths);
    if (conflict) problems.push('strength_conflict');
    if (matches.some((m) => m.medication.id !== barcodeMedication.id && m.score >= 0.85)) {
      problems.push('barcode_text_conflict');
    }
    candidates = [
      candidateFor(barcodeMedication, problems.length > 0 ? 0.6 : 1, conflict),
      ...candidates.filter((c) => c.medication_id !== barcodeMedication.id),
    ];
  } else if (matches.length > 0) {
    const [top, second] = matches;
    if (top.conflict) problems.push('strength_conflict');
    else if (top.ingredientOnly) problems.push('ingredient_only');
    else if (top.score < 0.85) problems.push('low_score');
    if (second && top.score - second.score < 0.12) problems.push('ambiguous');
  }

  const best = candidates[0] ?? null;
  const matchesExpected =
    expectedId !== null && best ? best.medication_id === expectedId : null;

  const alsoDueIds = input.also_due_medication_ids ?? [];
  const alsoDue =
    best !== null &&
    expectedId !== null &&
    best.medication_id !== expectedId &&
    alsoDueIds.includes(best.medication_id);

  let decision: AnalyzeResult['decision'];
  let reasons: string[];
  if (!best) {
    decision = 'unknown';
    reasons = ['not_found'];
  } else if (problems.length > 0) {
    decision = 'uncertain';
    reasons = problems;
  } else if (alsoDue) {
    decision = 'match';
    reasons = ['also_due_medication'];
  } else if (matchesExpected === false) {
    decision = 'mismatch';
    reasons = ['expected_medication_mismatch'];
  } else {
    decision = 'match';
    reasons = ['clear_match'];
  }

  return {
    decision,
    confidence: best?.score ?? 0,
    approval_allowed: decision === 'match',
    matches_expected: matchesExpected,
    best_candidate: best,
    candidates,
    expected_medication_id: expectedId,
    reasons,
    normalized_ocr_text: normText,
    barcode,
    ocr_text: text,
    ocr_confidence: text ? input.ocr_confidence ?? 0.95 : null,
    image_ref: input.image_base64 ? 'demo-camera' : null,
    source: barcode && text ? 'combined' : barcode ? 'barcode' : input.image_base64 ? 'image' : 'ocr_text',
    engine_version: 'demo-local',
    event_id: -Date.now(),
    alert_id: null,
  };
}

export function demoSummary(intakes: IntakeLog[]): AdherenceSummary {
  const by_status = { taken: 0, skipped: 0, missed: 0, pending: 0 };
  for (const item of intakes) by_status[item.status] += 1;
  const completed = by_status.taken + by_status.skipped + by_status.missed;
  return {
    patient_id: DEMO_PATIENT.id,
    start_date: null,
    end_date: null,
    total_logs: intakes.length,
    by_status,
    adherence_rate: completed ? Math.round((by_status.taken / completed) * 10000) / 10000 : null,
  };
}

export const DEMO_ALERTS: Alert[] = [
  {
    id: 1,
    patient_id: 1,
    analysis_event_id: null,
    alert_type: 'missed_dose',
    status: 'pending',
    message_tr: 'Örnek kayıt: İlaç henüz alınmadı uyarısı.',
    created_at: new Date().toISOString(),
    sent_at: null,
  },
];
