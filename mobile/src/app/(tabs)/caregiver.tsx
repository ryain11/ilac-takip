import React from 'react';
import { ActivityIndicator, Linking, StyleSheet, Text, View } from 'react-native';

import {
  Badge,
  BigButton,
  Card,
  Screen,
  ScreenHeader,
  SectionTitle,
} from '../../components/ui';
import { API_URL } from '../../lib/api';
import { formatDateTime } from '../../lib/schedule';
import { useApp } from '../../lib/store';
import { colors, fontSize, radius, spacing } from '../../lib/theme';
import type { AlertType, IntakeStatus } from '../../lib/types';

const ALERT_TYPE_LABELS: Record<AlertType, string> = {
  wrong_medication: 'Yanlış ilaç',
  uncertain_recognition: 'Belirsiz tanıma',
  missed_dose: 'Alınmayan doz',
};

const ALERT_STATUS: Record<
  string,
  { label: string; tone: 'success' | 'danger' | 'warning' | 'neutral' | 'primary' }
> = {
  pending: { label: 'Bekliyor', tone: 'warning' },
  sent: { label: 'Gönderildi', tone: 'success' },
  failed: { label: 'Başarısız', tone: 'danger' },
  cancelled: { label: 'İptal', tone: 'neutral' },
};

const INTAKE_LABELS: Record<IntakeStatus, string> = {
  taken: 'Alındı',
  skipped: 'Atlandı',
  missed: 'Kaçırıldı',
  pending: 'Bekliyor',
};

const INTAKE_TONES: Record<
  IntakeStatus,
  'success' | 'danger' | 'warning' | 'neutral' | 'primary'
> = {
  taken: 'success',
  skipped: 'warning',
  missed: 'danger',
  pending: 'primary',
};

export default function CaregiverScreen() {
  const {
    patient,
    medications,
    alerts,
    intakes,
    summary,
    demoMode,
    offline,
    refreshing,
    refresh,
  } = useApp();
  const unreachable = demoMode || offline;
  const caregivers = patient?.caregivers ?? [];
  const rate = summary.adherence_rate;
  const rateLabel = rate === null ? '—' : `%${Math.round(rate * 100)}`;

  const callCaregiver = (phone: string | null | undefined) => {
    if (!phone) return;
    const clean = phone.replace(/[^+\d]/g, '');
    void Linking.openURL(`tel:${clean}`);
  };

  return (
    <Screen>
      <ScreenHeader
        eyebrow="HASTA YAKINI"
        title="Yakınım"
        subtitle="Hasta yakınınızın görebileceği özet: ilaç uyumu, uyarılar ve bildirim kuyruğu."
      />

      <Card tone={unreachable ? 'warning' : 'success'}>
        <View style={styles.rowBetween}>
          <Text style={styles.cardTitle}>Sunucu Bağlantısı</Text>
          <Badge
            label={demoMode ? 'Demo' : offline ? 'Bağlantı yok' : 'Bağlı'}
            tone={unreachable ? 'warning' : 'success'}
          />
        </View>
        <Text style={styles.meta}>API adresi: {API_URL}</Text>
        <Text style={styles.bodyText}>
          {demoMode
            ? 'Yerel sunucuya ulaşılamadığı için örnek veriler gösteriliyor. Sunucuyu başlatıp yenileyin.'
            : offline
              ? 'Sunucuya ulaşılamıyor. Son alınan veriler gösteriliyor. Bağlantı geldiğinde yenileyin.'
              : 'MedAssist sunucusuna bağlısınız. Analizler ve onaylı ilaç kayıtları sunucudaki SQLite veritabanına yazılır.'}
        </Text>
        <BigButton
          title={unreachable ? 'Sunucuya Bağlanmayı Dene' : 'Verileri Yenile'}
          icon="🔄"
          variant="secondary"
          onPress={() => void refresh()}
          loading={refreshing}
        />
      </Card>

      <Card>
        <Text style={styles.cardTitle}>{patient?.full_name ?? 'Hasta'}</Text>
        {patient?.birth_date ? (
          <Text style={styles.meta}>Doğum tarihi: {patient.birth_date}</Text>
        ) : null}
        {patient?.notes ? <Text style={styles.bodyText}>{patient.notes}</Text> : null}
        {caregivers.length === 0 ? (
          <Text style={styles.meta}>Kayıtlı hasta yakını bulunmuyor.</Text>
        ) : (
          caregivers.map((caregiver) => (
            <View key={caregiver.id} style={styles.caregiverBox}>
              <Text style={styles.caregiverName}>
                👤 {caregiver.full_name}
                {caregiver.relationship ? ` (${caregiver.relationship})` : ''}
              </Text>
              {caregiver.phone ? (
                <Text style={styles.meta}>Telefon: {caregiver.phone}</Text>
              ) : null}
              {caregiver.email ? (
                <Text style={styles.meta}>E-posta: {caregiver.email}</Text>
              ) : null}
              {caregiver.phone ? (
                <BigButton
                  title="Yakını Ara"
                  icon="📞"
                  variant="ghost"
                  onPress={() => callCaregiver(caregiver.phone)}
                />
              ) : null}
            </View>
          ))
        )}
      </Card>

      <SectionTitle>İlaç Uyum Özeti</SectionTitle>
      <Card>
        <View style={styles.summaryTop}>
          <View style={styles.rateBox}>
            <Text style={styles.rateLabel}>UYUM ORANI</Text>
            <Text style={styles.rateValue}>{rateLabel}</Text>
          </View>
          <Text style={styles.summaryHint}>
            Tamamlanan (alınan, atlanan, kaçırılan) kayıtlar üzerinden hesaplanır.
          </Text>
        </View>
        <View style={styles.statGrid}>
          <StatBox label="Alındı" value={summary.by_status.taken} color={colors.success} bg={colors.successBg} />
          <StatBox label="Atlandı" value={summary.by_status.skipped} color={colors.warning} bg={colors.warningBg} />
          <StatBox label="Kaçırıldı" value={summary.by_status.missed} color={colors.danger} bg={colors.dangerBg} />
          <StatBox label="Bekliyor" value={summary.by_status.pending} color={colors.neutral} bg={colors.neutralBg} />
        </View>
      </Card>

      <SectionTitle>Uyarılar ({alerts.length})</SectionTitle>
      {alerts.length === 0 ? (
        <Card tone="muted">
          <Text style={styles.bodyText}>Henüz kayıtlı uyarı yok.</Text>
        </Card>
      ) : (
        alerts.map((alert) => {
          const status = ALERT_STATUS[alert.status] ?? {
            label: alert.status,
            tone: 'neutral' as const,
          };
          return (
            <Card
              key={alert.id}
              tone={alert.alert_type === 'wrong_medication' ? 'danger' : 'warning'}
            >
              <View style={styles.rowBetween}>
                <Text style={styles.alertType}>
                  {ALERT_TYPE_LABELS[alert.alert_type] ?? alert.alert_type}
                </Text>
                <Badge label={status.label} tone={status.tone} />
              </View>
              <Text style={styles.alertMessage}>{alert.message_tr}</Text>
              <Text style={styles.meta}>{formatDateTime(alert.created_at)}</Text>
            </Card>
          );
        })
      )}

      <SectionTitle>Son İlaç Kayıtları</SectionTitle>
      {intakes.length === 0 ? (
        <Card tone="muted">
          <Text style={styles.bodyText}>Henüz onaylanmış ilaç kaydı yok.</Text>
        </Card>
      ) : (
        intakes.slice(0, 8).map((intake) => {
          const medicationName = intake.medication_id
            ? medications.find((m) => m.id === intake.medication_id)?.name
            : undefined;
          return (
            <Card key={intake.id} style={styles.intakeCard}>
              <View style={styles.rowBetween}>
                <Text style={styles.intakeTitle}>
                  {INTAKE_LABELS[intake.status] ?? intake.status}
                </Text>
                <Badge
                  label={intake.confirmed_by_user ? 'Kullanıcı onaylı' : 'Onaysız'}
                  tone={INTAKE_TONES[intake.status] ?? 'neutral'}
                />
              </View>
              <Text style={styles.meta}>
                {formatDateTime(intake.scheduled_for ?? intake.created_at)}
                {medicationName ? ` • ${medicationName}` : intake.medication_id ? ` • İlaç #${intake.medication_id}` : ''}
              </Text>
            </Card>
          );
        })
      )}

      <Card tone="muted">
        <Text style={styles.cardTitle}>Telegram Bildirim Kuyruğu</Text>
        <Text style={styles.bodyText}>
          Yanlış ilaç uyarıları sunucuda `alerts` kuyruğuna yazılır. Telegram Bot API
          gönderimi sunucu tarafındaki bot yapılandırmasına bağlıdır; kuyrukta bekleyen
          uyarılar bu ekranda görünür.
        </Text>
        {refreshing ? (
          <ActivityIndicator color={colors.primary} size="large" />
        ) : null}
      </Card>
    </Screen>
  );
}

function StatBox({
  label,
  value,
  color,
  bg,
}: {
  label: string;
  value: number;
  color: string;
  bg: string;
}) {
  return (
    <View style={[styles.statBox, { backgroundColor: bg }]}>
      <Text style={[styles.statValue, { color }]}>{value}</Text>
      <Text style={[styles.statLabel, { color }]}>{label}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  rowBetween: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: spacing.sm,
    flexWrap: 'wrap',
  },
  cardTitle: {
    fontSize: fontSize.bodyLarge,
    fontWeight: '900',
    color: colors.text,
  },
  bodyText: {
    fontSize: fontSize.body,
    color: colors.text,
    lineHeight: 30,
  },
  meta: {
    fontSize: fontSize.caption,
    color: colors.textMuted,
    lineHeight: 25,
  },
  caregiverBox: {
    marginTop: spacing.sm,
    borderTopWidth: 2,
    borderTopColor: colors.border,
    paddingTop: spacing.md,
    gap: spacing.xs,
  },
  caregiverName: {
    fontSize: fontSize.body,
    fontWeight: '900',
    color: colors.text,
    lineHeight: 29,
  },
  summaryTop: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
    flexWrap: 'wrap',
  },
  rateBox: {
    backgroundColor: colors.successBg,
    borderRadius: radius.md,
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.md,
    alignItems: 'center',
    minWidth: 140,
  },
  rateLabel: {
    fontSize: 14,
    fontWeight: '900',
    color: colors.success,
    letterSpacing: 1,
  },
  rateValue: {
    fontSize: 46,
    fontWeight: '900',
    color: colors.success,
  },
  summaryHint: {
    flex: 1,
    minWidth: 180,
    fontSize: fontSize.caption,
    color: colors.textMuted,
    lineHeight: 25,
  },
  statGrid: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.sm,
    marginTop: spacing.sm,
  },
  statBox: {
    flexGrow: 1,
    flexBasis: 130,
    borderRadius: radius.md,
    padding: spacing.md,
    alignItems: 'center',
  },
  statValue: {
    fontSize: 34,
    fontWeight: '900',
  },
  statLabel: {
    fontSize: 16,
    fontWeight: '800',
  },
  alertType: {
    fontSize: fontSize.bodyLarge,
    fontWeight: '900',
    color: colors.text,
  },
  alertMessage: {
    fontSize: fontSize.body,
    color: colors.text,
    lineHeight: 30,
    fontWeight: '700',
  },
  intakeCard: {
    paddingVertical: spacing.md,
  },
  intakeTitle: {
    fontSize: fontSize.body,
    fontWeight: '900',
    color: colors.text,
  },
});
