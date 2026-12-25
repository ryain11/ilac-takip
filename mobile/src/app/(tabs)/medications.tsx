import { useRouter } from 'expo-router';
import React, { useMemo } from 'react';
import { StyleSheet, Text, View } from 'react-native';

import {
  Badge,
  BigButton,
  Card,
  Screen,
  ScreenHeader,
  SpeakButton,
} from '../../components/ui';
import { todayDoses } from '../../lib/schedule';
import { useApp } from '../../lib/store';
import { colors, fontSize, radius, spacing } from '../../lib/theme';
import type { Medication, Schedule } from '../../lib/types';

interface MedicationPlan {
  medication: Medication;
  schedules: Schedule[];
  times: string[];
  doses: string[];
}

export default function MedicationsScreen() {
  const router = useRouter();
  const { medications, schedules, setSelectedScheduleId, setSelectedDoseKey } = useApp();

  const plans = useMemo<MedicationPlan[]>(() => {
    const byId = new Map<number, Schedule[]>();
    for (const schedule of schedules) {
      if (!schedule.is_active) continue;
      const list = byId.get(schedule.medication_id) ?? [];
      list.push(schedule);
      byId.set(schedule.medication_id, list);
    }
    return medications.map((medication) => {
      const medSchedules = byId.get(medication.id) ?? [];
      const times = Array.from(new Set(medSchedules.flatMap((s) => s.times_of_day))).sort();
      const doses = Array.from(new Set(medSchedules.map((s) => s.dose_amount))).filter(
        Boolean,
      );
      return { medication, schedules: medSchedules, times, doses };
    });
  }, [medications, schedules]);

  const openScanner = (plan: MedicationPlan) => {
    const scheduleId =
      plan.schedules.find((schedule) => todayDoses([schedule]).length > 0)?.id ??
      plan.schedules[0]?.id ??
      null;
    setSelectedDoseKey(null);
    setSelectedScheduleId(scheduleId);
    router.push('/(tabs)/scan');
  };

  const spokenText = (plan: MedicationPlan) => {
    const { medication } = plan;
    const parts = [`${medication.name}.`];
    if (medication.dosage_strength) parts.push(`${medication.dosage_strength}.`);
    if (plan.times.length > 0) {
      parts.push(`Kullanım saatleri: ${plan.times.join(', ')}.`);
    }
    if (plan.doses.length > 0) parts.push(`Doz: ${plan.doses.join(', ')}.`);
    if (medication.usage_instructions_tr) parts.push(medication.usage_instructions_tr);
    return parts.join(' ');
  };

  return (
    <Screen>
      <ScreenHeader
        eyebrow="İLAÇ KUTUSU"
        title="İlaçlarım"
        subtitle="Kayıtlı ilaçlarınızı, kullanım saatlerini ve talimatlarını buradan sesli dinleyebilirsiniz."
      />

      {plans.length === 0 ? (
        <Card tone="muted">
          <Text style={styles.mutedText}>Henüz kayıtlı ilaç bulunmuyor.</Text>
        </Card>
      ) : (
        plans.map((plan) => (
          <Card key={plan.medication.id}>
            <View style={styles.titleRow}>
              <Text style={styles.medName}>{plan.medication.name}</Text>
              <Badge
                label={plan.medication.dosage_strength || plan.medication.pharmaceutical_form || 'İlaç'}
                tone="primary"
              />
            </View>
            {plan.medication.active_ingredient ? (
              <Text style={styles.ingredient}>
                Etken madde: {plan.medication.active_ingredient}
              </Text>
            ) : null}
            {plan.medication.manufacturer ? (
              <Text style={styles.meta}>{plan.medication.manufacturer}</Text>
            ) : null}

            {plan.times.length > 0 ? (
              <View style={styles.timeRow}>
                {plan.times.map((time) => (
                  <View key={time} style={styles.timePill}>
                    <Text style={styles.timePillText}>🕐 {time}</Text>
                  </View>
                ))}
              </View>
            ) : (
              <Text style={styles.meta}>Planlanmış kullanım saati yok.</Text>
            )}

            {plan.doses.length > 0 ? (
              <Text style={styles.dose}>Doz: {plan.doses.join(', ')}</Text>
            ) : null}

            {plan.medication.usage_instructions_tr ? (
              <View style={styles.instructionsBox}>
                <Text style={styles.instructionsLabel}>KULLANIM TALİMATI</Text>
                <Text style={styles.instructions}>
                  {plan.medication.usage_instructions_tr}
                </Text>
              </View>
            ) : null}

            <SpeakButton
              title="Sesli Oku"
              text={spokenText(plan)}
              variant="secondary"
            />
            <BigButton
              title="Bu İlacı Tara"
              subtitle="Kutuyu kameraya gösterin"
              icon="📷"
              variant="ghost"
              onPress={() => openScanner(plan)}
            />
          </Card>
        ))
      )}

      <Card tone="muted">
        <Text style={styles.infoTitle}>Dikkat</Text>
        <Text style={styles.mutedText}>
          Bu uygulama tanı veya doz önerisi vermez. İlaçlarınızı doktorunuzun
          söylediği şekilde kullanın. Emin olmadığınızda sesli okuma düğmesine basın
          veya bir yakınınızdan yardım isteyin.
        </Text>
      </Card>
    </Screen>
  );
}

const styles = StyleSheet.create({
  titleRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'flex-start',
    gap: spacing.sm,
    flexWrap: 'wrap',
  },
  medName: {
    flex: 1,
    minWidth: 180,
    fontSize: 26,
    fontWeight: '900',
    color: colors.text,
    lineHeight: 34,
  },
  ingredient: {
    fontSize: fontSize.body,
    color: colors.text,
    fontWeight: '800',
    lineHeight: 29,
  },
  meta: {
    fontSize: fontSize.caption,
    color: colors.textMuted,
    lineHeight: 25,
  },
  timeRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.xs,
  },
  timePill: {
    backgroundColor: colors.surfaceMuted,
    borderRadius: radius.pill,
    paddingHorizontal: 14,
    paddingVertical: 8,
    borderWidth: 1,
    borderColor: colors.border,
  },
  timePillText: {
    fontSize: fontSize.body,
    fontWeight: '900',
    color: colors.text,
  },
  dose: {
    fontSize: fontSize.body,
    color: colors.primaryDark,
    fontWeight: '800',
  },
  instructionsBox: {
    backgroundColor: colors.surfaceMuted,
    borderRadius: radius.md,
    padding: spacing.md,
    gap: 4,
  },
  instructionsLabel: {
    fontSize: 14,
    fontWeight: '900',
    letterSpacing: 1,
    color: colors.primary,
  },
  instructions: {
    fontSize: fontSize.body,
    color: colors.text,
    lineHeight: 30,
  },
  mutedText: {
    fontSize: fontSize.body,
    color: colors.textMuted,
    lineHeight: 30,
  },
  infoTitle: {
    fontSize: fontSize.bodyLarge,
    fontWeight: '900',
    color: colors.text,
  },
});
