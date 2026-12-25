import * as Speech from 'expo-speech';

export function speakTurkish(text: string) {
  const clean = text.trim();
  if (!clean) return;
  void Speech.stop();
  Speech.speak(clean, {
    language: 'tr-TR',
    rate: 0.88,
    pitch: 1.0,
    volume: 1.0,
  });
}

export function stopSpeaking() {
  void Speech.stop();
}

export function reminderSentence(medicationName?: string) {
  if (medicationName) {
    return `İlaç saatiniz geldi. Lütfen ${medicationName} kutusunu kameraya gösterin.`;
  }
  return 'İlaç saatiniz geldi. Lütfen ilacınızı kameraya gösterin.';
}

export function upcomingSentence(medicationName?: string, time?: string) {
  if (medicationName && time) {
    return `${time} saatindeki ilacınız: ${medicationName}.`;
  }
  return 'Şu an alınacak bir ilacınız yok.';
}

export function alsoDueSentence(medicationName: string, time: string) {
  return `Bu da ${time} ilacınız. ${medicationName}.`;
}

export function resultSentence(
  decision: 'match' | 'mismatch' | 'uncertain' | 'unknown',
  detectedName?: string | null,
  expectedName?: string | null,
  usage?: string | null,
) {
  switch (decision) {
    case 'match':
      return usage
        ? `Bu ilaç ${detectedName}. ${usage}`
        : `Bu ilaç ${detectedName}. Doğru ilaç.`;
    case 'mismatch':
      return `Dikkat! Yanlış ilaç. Beklenen ilaç ${expectedName ?? 'bilinmiyor'}. Gösterilen ilaç ${detectedName ?? 'bilinmiyor'}. Lütfen doğru ilacı gösterin.`;
    case 'uncertain':
      return 'Bu ilacı net göremedim. Lütfen kutuyu kameraya tekrar gösterin veya bir yakınınızdan yardım isteyin.';
    default:
      return 'Bu ilacı tanıyamadım. Lütfen kutuyu kameraya tekrar gösterin veya bir yakınınızdan yardım isteyin.';
  }
}
