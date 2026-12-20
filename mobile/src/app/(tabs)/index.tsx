import { useRouter } from 'expo-router';
import React, { useMemo } from 'react';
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
  formatTurkishDate,
  isDoseTaken,
  nextDose,
  timeToMinutes,
  todayDoses,
} from '../../lib/schedule';
import { reminderSentence } from '../../lib/speech';
import { useApp } from '../../lib/store';
import { colors, fontSize, spacing } from '../../lib/theme';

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

  const doses = useMemo(() => todayDoses(schedules), [schedules]);
  const next = useMemo(() => nextDose(doses, intakes), [doses, intakes]);
  const overdue = useMemo(() => {
    const now = currentMinutes();
    return doses.find(
      (dose) => timeToMinutes(dose.time) < now && !isDoseTaken(dose, intakes),
    );
  }, [doses, intakes]);

  const highlight = next ?? overdue ?? null;
  const isOverdue = !next && Boolean(overdue);
  const activeDose = highlight ?? doses[0] ?? null;

  const openScanner = (dose: typeof highlight) => {
    if (dose) {
      setSelectedScheduleId(dose.schedule.id);
      setSelectedDoseKey(dose.key);
    }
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
        eyebrow={formatTurkishDate()}
        title={`Merhaba, ${patient?.full_name?.split(' ')[0] ?? 'Hoş geldiniz'}`}
        subtitle="Bugünkü ilaç planınız aşağıda. Sesli dinlemek için 🔊 düğmesine basın."
      />

      <Card tone={isOverdue ? 'warning' : highlight ? 'default' : 'success'}>
        <View style={styles.cardTopRow}>
          <Text style={styles.cardEyebrow}>
            {isOverdue ? 'GECİKMİŞ İLAÇ' : 'SIRADAKİ İLAÇ'}
          </Text>
          {highlight ? (
            <Badge
              label={isDoseTaken(highlight, intakes) ? 'Alındı' : isOverdue ? 'Gecikti' : 'Bekliyor'}
              tone={isDoseTaken(highlight, intakes) ? 'success' : isOverdue ? 'danger' : 'primary'}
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
          onPress={() => openScanner(activeDose)}
        />
        <SpeakButton
          title="Hatırlatıcıyı Dinle"
          text={reminderSentence(highlight?.medication.name)}
        />
      </Card>

      <SectionTitle>Bugünün İlaçları</SectionTitle>
      {doses.length === 0 ? (
        <Card tone="muted">
          <Text style={styles.usageText}>Bugün için planlanmış ilaç bulunmuyor.</Text>
        </Card>
      ) : (
        doses.map((dose) => {
          const taken = isDoseTaken(dose, intakes);
          const late = !taken && timeToMinutes(dose.time) < currentMinutes();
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
