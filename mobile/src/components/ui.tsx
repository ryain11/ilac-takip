import React from 'react';
import {
  ActivityIndicator,
  Pressable,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  View,
  type StyleProp,
  type ViewStyle,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { useApp } from '../lib/store';
import { speakTurkish } from '../lib/speech';
import { colors, fontSize, radius, spacing } from '../lib/theme';

export function Screen({ children }: { children: React.ReactNode }) {
  const { demoMode, error, refreshing, refresh } = useApp();
  return (
    <SafeAreaView style={styles.safeArea} edges={['top']}>
      <ScrollView
        style={styles.scroll}
        contentContainerStyle={styles.scrollContent}
        keyboardShouldPersistTaps="handled"
        refreshControl={
          <RefreshControl
            refreshing={refreshing}
            onRefresh={() => void refresh()}
            colors={[colors.primary]}
            tintColor={colors.primary}
          />
        }
      >
        {demoMode ? (
          <View style={styles.demoBanner} accessibilityRole="alert">
            <Text style={styles.demoBannerText}>
              🧪 Demo verileri gösteriliyor. Sunucuya bağlanmak için ekranı aşağı çekip
              yenileyin.
            </Text>
          </View>
        ) : null}
        {error ? (
          <View style={styles.errorBanner} accessibilityRole="alert">
            <Text style={styles.errorBannerText}>{error}</Text>
          </View>
        ) : null}
        {children}
      </ScrollView>
    </SafeAreaView>
  );
}

export function ScreenHeader({
  eyebrow,
  title,
  subtitle,
}: {
  eyebrow?: string;
  title: string;
  subtitle?: string;
}) {
  return (
    <View style={styles.header}>
      {eyebrow ? <Text style={styles.eyebrow}>{eyebrow}</Text> : null}
      <Text style={styles.headerTitle} accessibilityRole="header">
        {title}
      </Text>
      {subtitle ? <Text style={styles.headerSubtitle}>{subtitle}</Text> : null}
    </View>
  );
}

export function Card({
  children,
  style,
  tone = 'default',
}: {
  children: React.ReactNode;
  style?: StyleProp<ViewStyle>;
  tone?: 'default' | 'success' | 'danger' | 'warning' | 'muted';
}) {
  const toneStyle =
    tone === 'success'
      ? styles.cardSuccess
      : tone === 'danger'
        ? styles.cardDanger
        : tone === 'warning'
          ? styles.cardWarning
          : tone === 'muted'
            ? styles.cardMuted
            : null;
  return <View style={[styles.card, toneStyle, style]}>{children}</View>;
}

export function SectionTitle({ children }: { children: React.ReactNode }) {
  return (
    <Text style={styles.sectionTitle} accessibilityRole="header">
      {children}
    </Text>
  );
}

export function Badge({
  label,
  tone = 'neutral',
}: {
  label: string;
  tone?: 'success' | 'danger' | 'warning' | 'neutral' | 'primary';
}) {
  const tones = {
    success: { bg: colors.successBg, fg: colors.success },
    danger: { bg: colors.dangerBg, fg: colors.danger },
    warning: { bg: colors.warningBg, fg: colors.warning },
    neutral: { bg: colors.neutralBg, fg: colors.neutral },
    primary: { bg: colors.surfaceMuted, fg: colors.primary },
  }[tone];
  return (
    <View style={[styles.badge, { backgroundColor: tones.bg }]}>
      <Text style={[styles.badgeText, { color: tones.fg }]}>{label}</Text>
    </View>
  );
}

export function BigButton({
  title,
  subtitle,
  icon,
  onPress,
  variant = 'primary',
  disabled = false,
  loading = false,
  style,
}: {
  title: string;
  subtitle?: string;
  icon?: string;
  onPress: () => void;
  variant?: 'primary' | 'secondary' | 'success' | 'danger' | 'ghost';
  disabled?: boolean;
  loading?: boolean;
  style?: StyleProp<ViewStyle>;
}) {
  const palette = {
    primary: { bg: colors.primary, fg: colors.white, border: colors.primary },
    secondary: { bg: colors.surface, fg: colors.primary, border: colors.primary },
    success: { bg: colors.success, fg: colors.white, border: colors.success },
    danger: { bg: colors.danger, fg: colors.white, border: colors.danger },
    ghost: { bg: colors.surfaceMuted, fg: colors.text, border: colors.surfaceMuted },
  }[variant];
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={subtitle ? `${title}. ${subtitle}` : title}
      disabled={disabled || loading}
      onPress={onPress}
      style={({ pressed }) => [
        styles.button,
        {
          backgroundColor: palette.bg,
          borderColor: palette.border,
          opacity: disabled ? 0.45 : pressed ? 0.82 : 1,
        },
        style,
      ]}
    >
      {loading ? (
        <ActivityIndicator color={palette.fg} size="large" />
      ) : (
        <>
          {icon ? <Text style={styles.buttonIcon}>{icon}</Text> : null}
          <View style={styles.buttonTextWrap}>
            <Text style={[styles.buttonTitle, { color: palette.fg }]}>{title}</Text>
            {subtitle ? (
              <Text style={[styles.buttonSubtitle, { color: palette.fg }]}>
                {subtitle}
              </Text>
            ) : null}
          </View>
        </>
      )}
    </Pressable>
  );
}

export function SpeakButton({
  text,
  title = 'Sesli Oku',
  variant = 'secondary',
}: {
  text: string;
  title?: string;
  variant?: 'primary' | 'secondary' | 'ghost';
}) {
  return (
    <BigButton
      title={title}
      icon="🔊"
      variant={variant}
      onPress={() => speakTurkish(text)}
    />
  );
}

const styles = StyleSheet.create({
  safeArea: {
    flex: 1,
    backgroundColor: colors.background,
  },
  scroll: {
    flex: 1,
  },
  scrollContent: {
    padding: spacing.md,
    paddingBottom: 40,
    gap: spacing.md,
  },
  demoBanner: {
    backgroundColor: colors.warningBg,
    borderWidth: 2,
    borderColor: '#EACB80',
    borderRadius: radius.md,
    padding: spacing.md,
  },
  demoBannerText: {
    color: colors.warning,
    fontSize: fontSize.caption,
    lineHeight: 24,
    fontWeight: '700',
  },
  errorBanner: {
    backgroundColor: colors.dangerBg,
    borderWidth: 2,
    borderColor: '#F2B8B2',
    borderRadius: radius.md,
    padding: spacing.md,
  },
  errorBannerText: {
    color: colors.danger,
    fontSize: fontSize.caption,
    lineHeight: 24,
    fontWeight: '700',
  },
  header: {
    gap: 4,
    marginBottom: spacing.xs,
  },
  eyebrow: {
    fontSize: fontSize.caption,
    fontWeight: '800',
    color: colors.primary,
    textTransform: 'uppercase',
    letterSpacing: 1,
  },
  headerTitle: {
    fontSize: fontSize.title,
    fontWeight: '900',
    color: colors.text,
    lineHeight: 38,
  },
  headerSubtitle: {
    fontSize: fontSize.body,
    color: colors.textMuted,
    lineHeight: 30,
  },
  card: {
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    padding: spacing.lg,
    borderWidth: 2,
    borderColor: colors.border,
    gap: spacing.sm,
  },
  cardSuccess: {
    backgroundColor: colors.successBg,
    borderColor: '#9FD6B2',
  },
  cardDanger: {
    backgroundColor: colors.dangerBg,
    borderColor: '#F2B8B2',
  },
  cardWarning: {
    backgroundColor: colors.warningBg,
    borderColor: '#EACB80',
  },
  cardMuted: {
    backgroundColor: colors.surfaceMuted,
    borderColor: colors.border,
  },
  sectionTitle: {
    fontSize: fontSize.bodyLarge,
    fontWeight: '900',
    color: colors.text,
    marginTop: spacing.sm,
  },
  badge: {
    alignSelf: 'flex-start',
    paddingHorizontal: 14,
    paddingVertical: 7,
    borderRadius: radius.pill,
  },
  badgeText: {
    fontSize: 16,
    fontWeight: '800',
  },
  button: {
    minHeight: 72,
    borderRadius: radius.md,
    borderWidth: 2,
    paddingHorizontal: spacing.lg,
    paddingVertical: 14,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: spacing.sm,
  },
  buttonIcon: {
    fontSize: 30,
  },
  buttonTextWrap: {
    flexShrink: 1,
    alignItems: 'center',
    gap: 2,
  },
  buttonTitle: {
    fontSize: fontSize.bodyLarge,
    fontWeight: '900',
    textAlign: 'center',
  },
  buttonSubtitle: {
    fontSize: 16,
    fontWeight: '600',
    textAlign: 'center',
    opacity: 0.9,
  },
});
