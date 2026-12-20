export const colors = {
  background: '#F2F5FA',
  surface: '#FFFFFF',
  surfaceMuted: '#E8EEF8',
  text: '#0B1F3A',
  textMuted: '#43556F',
  primary: '#0B4FD9',
  primaryDark: '#083A9E',
  success: '#0F7A3D',
  successBg: '#E4F4EA',
  danger: '#B42318',
  dangerBg: '#FDE8E6',
  warning: '#8A5A00',
  warningBg: '#FFF3D6',
  neutral: '#475467',
  neutralBg: '#EAECF0',
  border: '#D3DCEA',
  white: '#FFFFFF',
  overlay: 'rgba(11, 31, 58, 0.55)',
} as const;

export const spacing = {
  xs: 6,
  sm: 10,
  md: 16,
  lg: 22,
  xl: 30,
} as const;

export const radius = {
  sm: 12,
  md: 18,
  lg: 26,
  pill: 999,
} as const;

export const fontSize = {
  caption: 17,
  body: 21,
  bodyLarge: 24,
  title: 30,
  hero: 38,
  huge: 54,
} as const;

export const decisionStyles = {
  match: {
    label: 'DOĞRU İLAÇ',
    color: colors.success,
    background: colors.successBg,
    icon: '✅',
  },
  mismatch: {
    label: 'YANLIŞ İLAÇ',
    color: colors.danger,
    background: colors.dangerBg,
    icon: '⛔',
  },
  uncertain: {
    label: 'EMİN OLAMADIM',
    color: colors.warning,
    background: colors.warningBg,
    icon: '⚠️',
  },
  unknown: {
    label: 'İLAÇ TANINAMADI',
    color: colors.neutral,
    background: colors.neutralBg,
    icon: '❓',
  },
} as const;
