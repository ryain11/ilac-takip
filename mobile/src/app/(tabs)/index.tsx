import { useRouter } from 'expo-router';
import React, { useEffect, useMemo, useState } from 'react';
import { ActivityIndicator, StyleSheet, Text, View } from 'react-native';

import {
  Badge,
  BigButton,
  Card,
  Screen,
  ScreenHeader,
  SectionTitle,
  SpeakButton,
} from '../../components/ui';
import {
  currentMinutes,
  DUE_WINDOW_MINUTES,
  dueDose,
  formatTurkishDate,
  isDoseTaken,
  nextDose,
  timeToMinutes,
  todayDoses,
} from '../../lib/schedule';
import { reminderSentence, upcomingSentence } from '../../lib/speech';
import { useApp } from '../../lib/store';
import { colors, fontSize, spacing } from '../../lib/theme';
import type { DoseItem } from '../../lib/types';

export default function HomeScreen() {
  const router = useRouter();
  const {
    loading,
    patient,
    schedules,
    intakes,
    setSelectedScheduleId,
    setSelectedDoseKey,
  } = useApp();

  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 30000);
    return () => clearInterval(timer);
  }, []);

  const doses = useMemo(() => todayDoses(schedules, now), [schedules, now]);
  const due = useMemo(() => dueDose(doses, intakes, now), [doses, intakes, now]);
  const next = useMemo(() => nextDose(doses, intakes, now), [doses, intakes, now]);
  const overdue = useMemo(() => {
    const minutes = currentMinutes(now);
    return doses.find(
      (dose) => timeToMinutes(dose.time) < minutes && !isDoseTaken(dose, intakes, now),
    );
  }, [doses, intakes, now]);

  const highlight = due ?? next ?? overdue ?? null;
  const isOverdue = !due && !next && Boolean(overdue);

  const openScanner = (dose: DoseItem | null) => {
    setSelectedScheduleId(dose?.schedule.id ?? null);
    setSelectedDoseKey(dose?.key ?? null);
    router.push('/(tabs)/scan');
  };

  const speakDose = (name: string, dose: string, usage: string) => {
    const parts = [`${name}. ${dose} almalısınız.`];
    if (usage) parts.push(usage);
    return parts.join(' ');
  };

  if (loading) {
    return (
      <Screen>
        <View style={styles.loading}>
          <ActivityIndicator size="large" color={colors.primary} />
          <Text style={styles.loadingText}>İlaçlarınız yükleniyor...</Text>
        </View>
      </Screen>
    );
  }

  return (
    <Screen>
      <ScreenHeader
        eyebrow={formatTurkishDate(now)}
        title={`Merhaba, ${patient?.full_name?.split(' ')[0] ?? 'Hoş geldiniz'}`}
        subtitle="Bugünkü ilaç planınız aşağıda. Sesli dinlemek için 🔊 düğmesine basın."
      />

      <Card tone={isOverdue ? 'warning' : highlight ? 'default' : 'success'}>
        <View style={styles.cardTopRow}>
          <Text style={styles.cardEyebrow}>
            {due ? 'İlaç saatiniz geldi' : isOverdue ? 'GECİKMİŞ İLAÇ' : 'SIRADAKİ İLAÇ'}
          </Text>
          {highlight ? (
            <Badge
              label={isOverdue ? 'Gecikti' : 'Bekliyor'}
              tone={isOverdue ? 'danger' : 'primary'}
            />
          ) : null}
        </View>

        {highlight ? (
          <>
            <Text style={styles.timeText}>{highlight.time}</Text>
            <Text style={styles.medName}>{highlight.medication.name}</Text>
            <Text style={styles.doseText}>
              {highlight.schedule.dose_amount} • {highlight.medication.dosage_strength}
            </Text>
            {highlight.medication.usage_instructions_tr ? (
              <Text style={styles.usageText}>
                {highlight.medication.usage_instructions_tr}
              </Text>
            ) : null}
          </>
        ) : (
          <>
            <Text style={styles.medName}>Sıradaki ilaç yok</Text>
            <Text style={styles.usageText}>
              Bugün için planlı ilaçlarınız tamamlandı ya da ileriki bir saatte.
              Yeni bir ilaç göstermek için yine de kamerayı kullanabilirsiniz.
            </Text>
          </>
        )}

        <BigButton
          title="İlacımı Tara"
          subtitle="Kutuyu kameraya gösterin"
          icon="📷"
          onPress={() => openScanner(highlight)}
        />
        <SpeakButton
          title="Hatırlatıcıyı Dinle"
          text={
            due && highlight
              ? reminderSentence(highlight.medication.name)
              : upcomingSentence(highlight?.medication.name, highlight?.time)
          }
        />
      </Card>

      <SectionTitle>Bugünün İlaçları</SectionTitle>
      {doses.length === 0 ? (
        <Card tone="muted">
          <Text style={styles.usageText}>Bugün için planlanmış ilaç bulunmuyor.</Text>
        </Card>
      ) : (
        doses.map((dose) => {
          const taken = isDoseTaken(dose, intakes, now);
          const late =
            !taken && timeToMinutes(dose.time) + DUE_WINDOW_MINUTES <= currentMinutes(now);
          return (
            <Card key={dose.key} style={styles.doseCard}>
              <View style={styles.doseRow}>
                <View style={styles.timeBox}>
                  <Text style={styles.doseTime}>{dose.time}</Text>
                </View>
                <View style={styles.doseInfo}>
                  <Text style={styles.doseMedName}>{dose.medication.name}</Text>
                  <Text style={styles.doseText}>{dose.schedule.dose_amount}</Text>
                  <Badge
                    label={taken ? 'Alındı' : late ? 'Gecikti' : 'Bekliyor'}
                    tone={taken ? 'success' : late ? 'danger' : 'primary'}
                  />
                </View>
              </View>
              {dose.medication.usage_instructions_tr ? (
                <Text style={styles.usageText}>{dose.medication.usage_instructions_tr}</Text>
              ) : null}
              <View style={styles.doseActions}>
                <SpeakButton
                  title="Sesli Oku"
                  variant="ghost"
                  text={speakDose(
                    dose.medication.name,
                    dose.schedule.dose_amount,
                    dose.medication.usage_instructions_tr,
                  )}
                />
                <BigButton
                  title="Tara"
                  icon="📷"
                  variant="secondary"
                  onPress={() => openScanner(dose)}
                />
              </View>
            </Card>
          );
        })
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  loading: {
    paddingVertical: 80,
    alignItems: 'center',
    gap: spacing.md,
  },
  loadingText: {
    fontSize: fontSize.body,
    color: colors.textMuted,
    fontWeight: '700',
  },
  cardTopRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
    flexWrap: 'wrap',
  },
  cardEyebrow: {
    fontSize: 16,
    fontWeight: '900',
    color: colors.primary,
    letterSpacing: 1,
  },
  timeText: {
    fontSize: fontSize.huge,
    fontWeight: '900',
    color: colors.text,
    lineHeight: 60,
  },
  medName: {
    fontSize: 28,
    fontWeight: '900',
    color: colors.text,
    lineHeight: 36,
  },
  doseText: {
    fontSize: fontSize.body,
    fontWeight: '800',
    color: colors.primaryDark,
    lineHeight: 30,
  },
  usageText: {
    fontSize: fontSize.body,
    color: colors.textMuted,
    lineHeight: 30,
  },
  doseCard: {
    gap: spacing.md,
  },
  doseRow: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: spacing.md,
  },
  timeBox: {
    backgroundColor: colors.surfaceMuted,
    borderRadius: 16,
    paddingHorizontal: 14,
    paddingVertical: 12,
    minWidth: 92,
    alignItems: 'center',
  },
  doseTime: {
    fontSize: 26,
    fontWeight: '900',
    color: colors.text,
  },
  doseInfo: {
    flex: 1,
    gap: 6,
  },
  doseMedName: {
    fontSize: fontSize.bodyLarge,
    fontWeight: '900',
    color: colors.text,
    lineHeight: 32,
  },
  doseActions: {
    flexDirection: 'row',
    gap: spacing.sm,
    flexWrap: 'wrap',
  },
});
