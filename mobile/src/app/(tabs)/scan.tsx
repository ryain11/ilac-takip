import { CameraView, useCameraPermissions } from 'expo-camera';
import * as ImagePicker from 'expo-image-picker';
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Image,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';

import {
  Badge,
  BigButton,
  Card,
  Screen,
  ScreenHeader,
  SpeakButton,
} from '../../components/ui';
import { ApiError } from '../../lib/api';
import {
  isDoseTaken,
  scanDose,
  scheduledForToday,
  todayDoses,
} from '../../lib/schedule';
import { alsoDueSentence, resultSentence, speakTurkish } from '../../lib/speech';
import { useApp } from '../../lib/store';
import { colors, decisionStyles, fontSize, radius, spacing } from '../../lib/theme';
import type { AnalyzeResult, DoseItem } from '../../lib/types';

function reasonLabel(code: string) {
  const labels: Record<string, string> = {
    clear_match: 'Net eşleşme',
    name_match: 'İlaç adı eşleşti',
    barcode_match: 'Barkod eşleşti',
    expected_medication_matched: 'Beklenen ilaçla aynı',
    expected_medication_mismatch: 'Beklenen ilaçtan farklı',
    strength_conflict: 'Doz gücü uyuşmuyor',
    ingredient_only: 'Yalnızca etken madde eşleşti',
    ingredient_only_match: 'Yalnızca etken madde eşleşti',
    low_score: 'Benzerlik düşük',
    below_approval_threshold: 'Benzerlik düşük',
    below_candidate_threshold: 'Benzerlik çok düşük',
    ocr_confidence_low: 'Kamera okuma güveni düşük',
    image_quality_low: 'Fotoğraf net değil',
    image_too_small: 'Fotoğraf çok küçük',
    image_too_dark: 'Fotoğraf çok karanlık',
    image_too_bright: 'Fotoğraf çok parlak',
    image_too_blurry: 'Fotoğraf bulanık',
    image_unreadable: 'Fotoğraf okunamadı',
    no_text_extracted: 'Yazı okunamadı',
    not_found: 'Kayıtlı ilaç bulunamadı',
    barcode_not_found: 'Barkod kayıtlı değil',
    ambiguous: 'Birden fazla ilaç benzer',
    ambiguous_candidates: 'Birden fazla ilaç benzer',
    barcode_text_conflict: 'Barkod ve kutudaki yazı farklı',
    also_due_medication: 'Aynı saatte başka ilacınız da var',
  };
  return labels[code] ?? code;
}

function alsoDueDoseFor(doses: DoseItem[], dose: DoseItem | null, result: AnalyzeResult | null) {
  if (!dose || !result?.reasons.includes('also_due_medication')) return null;
  const detectedId = result.best_candidate?.medication_id ?? null;
  return (
    doses.find((item) => item.time === dose.time && item.medication.id === detectedId) ?? null
  );
}

function scanErrorMessage(err: unknown) {
  if (err instanceof ApiError && err.serverMessage?.toLowerCase().includes('tesseract')) {
    return 'Sunucuda OCR motoru (Tesseract) kurulu değil. Kutudaki ilacın adını aşağıdaki metin alanına yazarak tekrar deneyin.';
  }
  return err instanceof Error ? err.message : 'Analiz sırasında hata oluştu.';
}

export default function ScanScreen() {
  const {
    patient,
    schedules,
    medications,
    intakes,
    selectedScheduleId,
    selectedDoseKey,
    setSelectedDoseKey,
    setSelectedScheduleId,
    analyze,
    confirmIntake,
  } = useApp();
  const [cameraPermission, requestCameraPermission] = useCameraPermissions();

  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 30000);
    return () => clearInterval(timer);
  }, []);

  const doses = useMemo(() => todayDoses(schedules, now), [schedules, now]);

  const [text, setText] = useState('');
  const [barcode, setBarcode] = useState('');
  const [imageBase64, setImageBase64] = useState<string | null>(null);
  const [imageUri, setImageUri] = useState<string | null>(null);
  const [showScanner, setShowScanner] = useState(false);
  const [analyzing, setAnalyzing] = useState(false);
  const [analysis, setAnalysis] = useState<{
    dose: DoseItem | null;
    result: AnalyzeResult;
  } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  // Bumped whenever the inputs change, so an analysis still running is discarded.
  const inputVersion = useRef(0);

  const invalidateAnalysis = useCallback(() => {
    inputVersion.current += 1;
    setAnalysis(null);
  }, []);

  useEffect(() => {
    invalidateAnalysis();
  }, [selectedDoseKey, selectedScheduleId, invalidateAnalysis]);

  const selectedDose = useMemo(
    () =>
      scanDose(
        doses,
        intakes,
        { doseKey: selectedDoseKey, scheduleId: selectedScheduleId },
        now,
      ),
    [doses, intakes, now, selectedDoseKey, selectedScheduleId],
  );

  // A result only applies to the dose it was checked against.
  const currentAnalysis =
    analysis &&
    (analysis.dose
      ? analysis.dose.key === selectedDose?.key || isDoseTaken(analysis.dose, intakes, now)
      : selectedDose === null)
      ? analysis
      : null;
  const result = currentAnalysis?.result ?? null;
  const analysisDose = currentAnalysis?.dose ?? null;
  const alsoDueDose = alsoDueDoseFor(doses, analysisDose, result);
  // The dose this scan can record: the also-due dose when the box is that one.
  const confirmTarget = !result
    ? null
    : result.reasons.includes('also_due_medication')
      ? alsoDueDose
      : analysisDose;
  const confirmed = Boolean(confirmTarget && isDoseTaken(confirmTarget, intakes, now));

  const detectedMedication = useMemo(
    () => medications.find((m) => m.id === result?.best_candidate?.medication_id) ?? null,
    [medications, result],
  );
  const expectedMedicationFromResult = useMemo(
    () => medications.find((m) => m.id === result?.expected_medication_id) ?? null,
    [medications, result],
  );

  const sentence = useMemo(() => {
    if (!result) return '';
    if (alsoDueDose) return alsoDueSentence(alsoDueDose.medication.name, alsoDueDose.time);
    return resultSentence(
      result.decision,
      result.best_candidate?.name ?? detectedMedication?.name,
      expectedMedicationFromResult?.name,
      detectedMedication?.usage_instructions_tr,
    );
  }, [alsoDueDose, detectedMedication, expectedMedicationFromResult, result]);

  const takePhoto = async () => {
    setError(null);
    try {
      const permission = await ImagePicker.requestCameraPermissionsAsync();
      if (!permission.granted) {
        setError('Kamera izni verilmedi. Lütfen ayarlardan kamera iznini açın.');
        return;
      }
      const outcome = await ImagePicker.launchCameraAsync({
        mediaTypes: ['images'],
        quality: 0.55,
        base64: true,
      });
      if (!outcome.canceled && outcome.assets[0]) {
        const asset = outcome.assets[0];
        setImageUri(asset.uri);
        setImageBase64(asset.base64 ?? null);
        setText('');
        setBarcode('');
        invalidateAnalysis();
        if (!asset.base64) {
          setError('Fotoğraf verisi alınamadı. Kutudaki metni aşağıya yazabilirsiniz.');
        }
      }
    } catch {
      setError('Kamera açılamadı. Kutudaki metni aşağıya yazabilirsiniz.');
    }
  };

  const pickFromGallery = async () => {
    setError(null);
    try {
      const permission = await ImagePicker.requestMediaLibraryPermissionsAsync();
      if (!permission.granted) {
        setError('Galeri izni verilmedi.');
        return;
      }
      const outcome = await ImagePicker.launchImageLibraryAsync({
        mediaTypes: ['images'],
        quality: 0.55,
        base64: true,
      });
      if (!outcome.canceled && outcome.assets[0]) {
        const asset = outcome.assets[0];
        setImageUri(asset.uri);
        setImageBase64(asset.base64 ?? null);
        setText('');
        setBarcode('');
        invalidateAnalysis();
      }
    } catch {
      setError('Galeri açılamadı.');
    }
  };

  const openBarcodeScanner = async () => {
    setError(null);
    if (!cameraPermission?.granted) {
      const permission = await requestCameraPermission();
      if (!permission.granted) {
        setError('Barkod okutmak için kamera izni gerekiyor.');
        return;
      }
    }
    setShowScanner(true);
  };

  const handleAnalyze = async () => {
    const cleanText = text.trim();
    const cleanBarcode = barcode.trim();
    if (!cleanText && !cleanBarcode && !imageBase64) {
      setError('Lütfen ilacı kamerayla çekin, barkod okutun veya kutudaki metni yazın.');
      return;
    }
    const dose = selectedDose;
    const alsoDueIds = dose
      ? Array.from(
          new Set(
            doses
              .filter(
                (item) =>
                  item.time === dose.time &&
                  item.medication.id !== dose.medication.id &&
                  !isDoseTaken(item, intakes, now),
              )
              .map((item) => item.medication.id),
          ),
        )
      : [];
    invalidateAnalysis();
    const version = inputVersion.current;
    setAnalyzing(true);
    setError(null);
    try {
      const response = await analyze({
        patient_id: patient?.id,
        text: cleanText || undefined,
        barcode: cleanBarcode || undefined,
        image_base64: !cleanText && !cleanBarcode ? imageBase64 ?? undefined : undefined,
        ocr_confidence: cleanText ? 0.95 : undefined,
        expected_medication_id: dose?.medication.id ?? null,
        also_due_medication_ids: alsoDueIds,
      });
      if (version !== inputVersion.current) return;
      setAnalysis({ dose, result: response });
      const alsoDue = alsoDueDoseFor(doses, dose, response);
      const usage = medications.find(
        (m) => m.id === response.best_candidate?.medication_id,
      )?.usage_instructions_tr;
      speakTurkish(
        alsoDue
          ? alsoDueSentence(alsoDue.medication.name, alsoDue.time)
          : resultSentence(
              response.decision,
              response.best_candidate?.name,
              dose?.medication.name,
              usage,
            ),
      );
    } catch (err) {
      if (version !== inputVersion.current) return;
      setError(scanErrorMessage(err));
    } finally {
      setAnalyzing(false);
    }
  };

  const handleConfirm = async () => {
    if (!result || !confirmTarget || confirmed) return;
    setConfirming(true);
    setError(null);
    try {
      await confirmIntake({
        result,
        scheduleId: confirmTarget.schedule.id,
        scheduledFor: scheduledForToday(confirmTarget.time),
      });
      // Do not let this box's data be reused for the next dose.
      setText('');
      setBarcode('');
      setImageBase64(null);
      setImageUri(null);
      speakTurkish('İlacınız alındı olarak kaydedildi. Afiyet olsun.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Kayıt sırasında hata oluştu.');
    } finally {
      setConfirming(false);
    }
  };

  const decisionInfo = result ? decisionStyles[result.decision] : null;

  return (
    <Screen>
      <ScreenHeader
        eyebrow="İLAÇ TANIMA"
        title="İlacımı Tara"
        subtitle="İlaç kutusunu kameraya gösterin ya da barkodunu okutun. Sonucu sesli olarak dinleyeceksiniz."
      />

      <Card>
        <Text style={styles.label}>Hangi ilaç saati için tarıyorsunuz?</Text>
        <ScrollView horizontal showsHorizontalScrollIndicator={false}>
          <View style={styles.chipsRow}>
            {doses.map((dose) => {
              const active = dose.key === selectedDose?.key;
              return (
                <Pressable
                  key={dose.key}
                  accessibilityRole="button"
                  accessibilityLabel={`${dose.time} ${dose.medication.name}`}
                  onPress={() => {
                    setSelectedDoseKey(dose.key);
                    setSelectedScheduleId(dose.schedule.id);
                  }}
                  style={[styles.chip, active && styles.chipActive]}
                >
                  <Text style={[styles.chipTime, active && styles.chipTextActive]}>
                    {dose.time}
                  </Text>
                  <Text style={[styles.chipName, active && styles.chipTextActive]}>
                    {dose.medication.name}
                  </Text>
                </Pressable>
              );
            })}
          </View>
        </ScrollView>
        {selectedDose ? (
          <Text style={styles.helperText}>
            Beklenen ilaç: {selectedDose.medication.name} ({selectedDose.schedule.dose_amount})
          </Text>
        ) : (
          <Text style={styles.helperText}>Bugün için planlı bir doz yok.</Text>
        )}
      </Card>

      <Card>
        {imageUri ? (
          <Image source={{ uri: imageUri }} style={styles.preview} resizeMode="cover" />
        ) : (
          <View style={styles.cameraPlaceholder}>
            <Text style={styles.cameraPlaceholderIcon}>📷</Text>
            <Text style={styles.cameraPlaceholderText}>
              İlaç kutusunun adı okunacak şekilde fotoğrafını çekin.
            </Text>
          </View>
        )}
        <BigButton
          title="Kamera ile Fotoğraf Çek"
          icon="📸"
          onPress={() => void takePhoto()}
        />
        <View style={styles.twoButtons}>
          <BigButton
            title="Barkod Tara"
            icon="🏷️"
            variant="secondary"
            onPress={() => void openBarcodeScanner()}
            style={styles.flexButton}
          />
          <BigButton
            title="Galeriden Seç"
            icon="🖼️"
            variant="ghost"
            onPress={() => void pickFromGallery()}
            style={styles.flexButton}
          />
        </View>

        {showScanner && cameraPermission?.granted ? (
          <View style={styles.scannerBox}>
            <CameraView
              style={styles.camera}
              facing="back"
              barcodeScannerSettings={{
                barcodeTypes: ['ean13', 'ean8', 'qr', 'code128', 'upc_a', 'upc_e', 'datamatrix'],
              }}
              onBarcodeScanned={({ data }) => {
                setBarcode(data);
                setText('');
                setImageBase64(null);
                setImageUri(null);
                setShowScanner(false);
                invalidateAnalysis();
              }}
            />
            <Text style={styles.helperText}>
              Barkodu yeşil çerçevenin içine getirin. Okunduğunda alan otomatik dolar.
            </Text>
            <BigButton
              title="Barkod Taramayı Kapat"
              variant="ghost"
              onPress={() => setShowScanner(false)}
            />
          </View>
        ) : null}
      </Card>

      <Card tone="muted">
        <Text style={styles.label}>Kutudaki metin (isteğe bağlı)</Text>
        <TextInput
          style={styles.input}
          value={text}
          onChangeText={(value) => {
            setText(value);
            invalidateAnalysis();
          }}
          placeholder="Örn: Ağrıkes 500 mg Tablet"
          placeholderTextColor="#73839B"
          autoCapitalize="words"
          accessibilityLabel="İlaç kutusundaki metin"
        />
        <Text style={styles.label}>Barkod veya QR değeri (isteğe bağlı)</Text>
        <TextInput
          style={styles.input}
          value={barcode}
          onChangeText={(value) => {
            setBarcode(value);
            invalidateAnalysis();
          }}
          placeholder="Örn: 8690000000001"
          placeholderTextColor="#73839B"
          autoCapitalize="none"
          accessibilityLabel="Barkod numarası"
        />
        <Text style={styles.helperText}>
          Kamera ile görüntü tanıma sunucudaki OCR motorunu kullanır. Sunucu OCR
          yapamazsa kutu üzerindeki adı buraya yazabilirsiniz.
        </Text>
      </Card>

      {error ? (
        <Card tone="danger">
          <Text style={styles.errorText}>⚠️ {error}</Text>
        </Card>
      ) : null}

      <BigButton
        title="İlacı Kontrol Et"
        subtitle="Doğru ilaç mı diye güvenle kontrol edelim"
        icon="🔎"
        onPress={() => void handleAnalyze()}
        loading={analyzing}
      />

      {result && decisionInfo ? (
        <>
          <Card
            tone={
              result.decision === 'match'
                ? 'success'
                : result.decision === 'mismatch'
                  ? 'danger'
                  : result.decision === 'uncertain'
                    ? 'warning'
                    : 'muted'
            }
          >
            <Text style={styles.resultIcon}>{decisionInfo.icon}</Text>
            <Text style={[styles.resultLabel, { color: decisionInfo.color }]}>
              {decisionInfo.label}
            </Text>
            {result.best_candidate ? (
              <Text style={styles.resultMedName}>{result.best_candidate.name}</Text>
            ) : (
              <Text style={styles.resultMedName}>Kayıtlı ilaçla eşleşmedi</Text>
            )}
            <Text style={styles.confidenceText}>
              Güven: %{Math.round(result.confidence * 100)}
            </Text>
            {result.decision === 'mismatch' ? (
              <Text style={styles.resultWarning}>
                Beklenen ilaç: {expectedMedicationFromResult?.name ?? 'Bilinmiyor'}
                {'\n'}Algılanan ilaç: {result.best_candidate?.name ?? 'Bilinmiyor'}
                {'\n'}Bu ilacı almayın. Yakınınıza uyarı kaydedildi.
              </Text>
            ) : null}
            {alsoDueDose ? (
              <Text style={styles.resultWarning}>
                Bu da {alsoDueDose.time} ilacınız: {alsoDueDose.medication.name}.
              </Text>
            ) : null}
            {result.decision === 'match' && detectedMedication?.usage_instructions_tr ? (
              <Text style={styles.resultUsage}>
                {detectedMedication.usage_instructions_tr}
              </Text>
            ) : null}
            {result.decision === 'uncertain' || result.decision === 'unknown' ? (
              <Text style={styles.resultWarning}>
                Güvenli sonuç için ilacı tekrar gösterin veya bir yakınınızdan yardım
                isteyin.
              </Text>
            ) : null}
            {result.reasons.length > 0 ? (
              <View style={styles.reasonWrap}>
                {result.reasons.slice(0, 4).map((reason) => (
                  <Badge key={reason} label={reasonLabel(reason)} tone="neutral" />
                ))}
              </View>
            ) : null}
            <SpeakButton title="Sonucu Tekrar Dinle" text={sentence} />
          </Card>

          {result.decision === 'match' && result.approval_allowed && !confirmTarget ? (
            <Card tone="warning">
              <Text style={styles.resultWarning}>
                Bu ilaç için şu an planlı bir doz yok. Kayıt yapılmayacak.
              </Text>
            </Card>
          ) : null}

          {result.decision === 'match' && result.approval_allowed && confirmTarget ? (
            <Card tone="success">
              <Text style={styles.confirmTitle}>
                {confirmed ? 'İlaç alındı olarak kaydedildi' : 'İlacı aldınız mı?'}
              </Text>
              <Text style={styles.resultUsage}>
                {confirmed
                  ? 'Yakınınıza bilgi kaydedildi. Sağlıklı günler dileriz.'
                  : 'Sesli bilgiyi dinledikten sonra ilacınızı alın ve aşağıdaki büyük düğmeye basın.'}
              </Text>
              <BigButton
                title={confirmed ? 'Kaydedildi' : 'İlacımı Aldım'}
                subtitle={confirmed ? 'Teşekkürler' : 'Onaylıyorum'}
                icon={confirmed ? '✅' : '✔️'}
                variant="success"
                disabled={confirmed}
                loading={confirming}
                onPress={() => void handleConfirm()}
              />
            </Card>
          ) : null}
        </>
      ) : null}

      {analyzing ? (
        <View style={styles.analyzingRow}>
          <ActivityIndicator size="large" color={colors.primary} />
          <Text style={styles.helperText}>İlaç kontrol ediliyor...</Text>
        </View>
      ) : null}
    </Screen>
  );
}

const styles = StyleSheet.create({
  label: {
    fontSize: fontSize.body,
    fontWeight: '800',
    color: colors.text,
  },
  helperText: {
    fontSize: fontSize.caption,
    color: colors.textMuted,
    lineHeight: 25,
  },
  chipsRow: {
    flexDirection: 'row',
    gap: spacing.sm,
    paddingVertical: 4,
  },
  chip: {
    borderWidth: 2,
    borderColor: colors.border,
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    paddingHorizontal: 16,
    paddingVertical: 12,
    maxWidth: 230,
    gap: 4,
  },
  chipActive: {
    backgroundColor: colors.primary,
    borderColor: colors.primary,
  },
  chipTime: {
    fontSize: fontSize.bodyLarge,
    fontWeight: '900',
    color: colors.text,
  },
  chipName: {
    fontSize: 16,
    fontWeight: '700',
    color: colors.textMuted,
  },
  chipTextActive: {
    color: colors.white,
  },
  preview: {
    width: '100%',
    height: 220,
    borderRadius: radius.md,
    backgroundColor: colors.surfaceMuted,
  },
  cameraPlaceholder: {
    width: '100%',
    minHeight: 190,
    borderRadius: radius.md,
    borderWidth: 2,
    borderStyle: 'dashed',
    borderColor: colors.border,
    backgroundColor: colors.surfaceMuted,
    alignItems: 'center',
    justifyContent: 'center',
    padding: spacing.lg,
    gap: spacing.sm,
  },
  cameraPlaceholderIcon: {
    fontSize: 54,
  },
  cameraPlaceholderText: {
    fontSize: fontSize.body,
    color: colors.textMuted,
    textAlign: 'center',
    lineHeight: 28,
    fontWeight: '700',
  },
  twoButtons: {
    flexDirection: 'row',
    gap: spacing.sm,
    flexWrap: 'wrap',
  },
  flexButton: {
    flexGrow: 1,
    flexBasis: 150,
  },
  scannerBox: {
    gap: spacing.sm,
  },
  camera: {
    width: '100%',
    height: 260,
    borderRadius: radius.md,
    overflow: 'hidden',
  },
  input: {
    backgroundColor: colors.surface,
    borderWidth: 2,
    borderColor: colors.border,
    borderRadius: radius.md,
    paddingHorizontal: spacing.md,
    paddingVertical: 14,
    fontSize: fontSize.body,
    color: colors.text,
    fontWeight: '700',
  },
  errorText: {
    color: colors.danger,
    fontSize: fontSize.body,
    fontWeight: '800',
    lineHeight: 30,
  },
  resultIcon: {
    fontSize: 54,
    textAlign: 'center',
  },
  resultLabel: {
    fontSize: 22,
    fontWeight: '900',
    letterSpacing: 1,
    textAlign: 'center',
  },
  resultMedName: {
    fontSize: 28,
    fontWeight: '900',
    color: colors.text,
    textAlign: 'center',
    lineHeight: 36,
  },
  confidenceText: {
    fontSize: fontSize.caption,
    fontWeight: '800',
    color: colors.textMuted,
    textAlign: 'center',
  },
  resultWarning: {
    fontSize: fontSize.body,
    fontWeight: '800',
    color: colors.text,
    lineHeight: 30,
  },
  resultUsage: {
    fontSize: fontSize.body,
    color: colors.text,
    lineHeight: 30,
  },
  reasonWrap: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.xs,
  },
  confirmTitle: {
    fontSize: 26,
    fontWeight: '900',
    color: colors.text,
  },
  analyzingRow: {
    alignItems: 'center',
    gap: spacing.sm,
    paddingVertical: spacing.md,
  },
});
