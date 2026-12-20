# MedAssist — Yapay Zekâ Analizörü ve Veritabanı Arka Ucu

Bu depo, proje raporu PDF'inde anlatılan yapay zekâ destekli ilaç takip projesinin arka ucunu ve eşlik eden **React Native (Expo)** mobil uygulamasını içerir:

1. **Yapay zekâ analizör sistemi** — Türkçe OCR metni ve barkod üzerinden güvenli ilaç kararları.
2. **Yerel veritabanı** — ilaçlar, hastalar, kullanım planları, analiz kayıtları, ilaç kullanım onayları ve hasta yakını uyarıları için SQLite şeması ve depoları.
3. **Mobil uygulama (`mobile/`)** — sesli geri bildirim (`expo-speech`), kamera/barkod tarama, ilaç saatleri, onaylı kullanım kaydı ve hasta yakını özeti içeren yaşlı dostu Türkçe arayüz. Yeni yerel HTTP API'sine (`medassist serve`) bağlanır; sunucu erişilemezse kurgusal demo verilerine düşer.

Firebase servisleri ve gerçek Telegram mesaj gönderimi henüz uygulanmadı. Kod, tanımlayıcılar ve teknik dokümantasyon İngilizcedir; kullanıcıya gösterilen mesajlar (örneğin uyarı metni) ve bu Türkçe doküman Türkçedir. İngilizce sürüm için [`README.md`](README.md) dosyasına bakın.

> Bu bir prototip arka uçtur. Tıbbi cihaz değildir; tanı veya doz önerisi vermez. `medassist/data/sample_data.json` içindeki tüm örnek veriler kurgusaldır.

## Hızlı başlangıç

Temel işlevler için ek paket gerekmez (Python 3.11+, 3.13 ile test edildi; standart kütüphane `sqlite3` kullanılır). Görüntü kalitesi kontrolü için Pillow + numpy isteğe bağlıdır.

```bash
cd <depo-kökü>

# Veritabanı şemasını oluştur ve kurgusal örnek verileri ekle
python3 -m medassist --db data/medassist.db init-db --seed

# Kayıtlı ilaçları listele
python3 -m medassist --db data/medassist.db list-medications

# Beklenen ilaçla doğru ilaç analizi
python3 -m medassist --db data/medassist.db analyze \
  --patient-id 1 --text "Ağrıkes 500 mg Tablet" --expected-medication-id 1

# Yanlış ilaç analizi (Türkçe yanlış ilaç uyarısı oluşturur)
python3 -m medassist --db data/medassist.db analyze \
  --patient-id 1 --text "ŞekerDenge 10 mg Tablet" --expected-medication-id 1

# Yalnızca barkod ile analiz
python3 -m medassist --db data/medassist.db analyze --barcode 8690000000001

# Onaylanmış analiz kaydına bağlı kullanıcı onaylı ilaç kullanımı kaydet
python3 -m medassist --db data/medassist.db record-intake \
  --patient-id 1 --analysis-id 1 --scheduled-for 2026-01-02T08:00:00Z

# Uyum özeti ve uyarıları göster
python3 -m medassist --db data/medassist.db report --patient-id 1
python3 -m medassist --db data/medassist.db list-alerts --patient-id 1
```

`--db` genel bir seçenektir ve alt komuttan **önce** yazılmalıdır. Verilmezse `MEDASSIST_DB` ortam değişkeni veya geçerli dizine göre `data/medassist.db` kullanılır. `medassist` paketinin içe aktarılabilmesi için komutları depo kök dizininden çalıştırın.

### Testleri çalıştırma

```bash
cd <depo-kökü>
python3 -m unittest discover -s tests -v
```

Bu ortamda `pytest` kurulu değildir; testler standart `unittest` ile yazılmıştır.

### Yerel HTTP API'sini çalıştırma

```bash
python3 -m medassist --db data/medassist.db init-db --seed
python3 -m medassist --db data/medassist.db serve --host 0.0.0.0 --port 8080
```

Uç noktalar: `GET /api/health`, `/api/medications`, `/api/patients`, `/api/patients/{id}/schedules|summary|intakes|alerts` ve `POST /api/analyze`, `POST /api/intakes`. Sunucu Python standart kütüphanesini kullanır ve kimlik doğrulaması yoktur; yalnızca güvenilen yerel ağda kullanın.

### Mobil uygulama (React Native / Expo)

Uygulama `mobile/` altındadır (Expo SDK 58, Expo Router, TypeScript). Ekranlar: Bugün (sıradaki doz, günün planı, sesli hatırlatıcı), Tara (kamera/canlı barkod tarama, manuel OCR/barkod yedeği, sesli sonuç, onaylı "İlacımı Aldım"), İlaçlarım (büyük yazılı kullanım talimatları) ve Yakınım (uyum özeti, uyarılar, son kayıtlar, Telegram kuyruğu).

```bash
cd mobile
npm install
npm run typecheck
npm run lint
npx expo export --platform web   # isteğe bağlı paket kontrolü

# API adresini verip Expo'yu başlatın
EXPO_PUBLIC_API_URL=http://<sunucu-ip>:8080 npx expo start
```

`EXPO_PUBLIC_API_URL` verilmezse Android emülatörü `http://10.0.2.2:8080`, iOS/web `http://127.0.0.1:8080` kullanır. Fiziksel telefonda bilgisayarın LAN IP'sini kullanın ve API'yi `--host 0.0.0.0` ile başlatın. `image_base64` ile sunucu tarafı kamera OCR'ı `tesseract` ikilisi ve Türkçe dil verisi gerektirir (`tesseract-ocr`, `tesseract-ocr-tur`); yoksa uygulamada kutu metnini veya barkodu yazın. API'ye ulaşılamazsa uygulama etiketli demo verilerini kullanır.

## Uygulanan bileşenler

### Yapay zekâ analizörü (`medassist/analyzer/`)

- **Türkçe metin normalleştirme** (`normalizer.py`): Türkçe karakterleri (`İ/I/ı/ğ/ü/ş/ö/ç`), büyük/küçük harf, noktalama ve ondalık virgülü eşler; birimleri normalize eder (`500MG` → `500 mg`). Doz güçleri kanonik birimlere dönüştürülür (`0.5 g` = `500 mg`, `1000 mcg` = `1 mg`).
- **Bulanık eşleştirme** (`matching.py`): OCR metnini kayıtlı ilaç adları, takma adlar ve etken maddelerle karşılaştırır. Form kelimeleri (`tablet`, `şurup` vb.) ve fazladan OCR kelimeleri eşleşmeyi engellemez. Yalnızca etken madde eşleşmesi `0.60` ile sınırlandırılır ve otomatik onaylanamaz.
- **Barkod / karekod arama**: veritabanı kataloğunda normalize edilmiş birebir tanımlayıcı eşleşmesi.
- **Güvenlik karar motoru** (`engine.py`): `match`, `mismatch`, `uncertain` veya `unknown` kararı ile birlikte `approval_allowed`, güven değeri, neden kodları ve sıralı adaylar döndürür.
- **Takılabilir OCR** (`ocr.py`): `TesseractOcrEngine` isteğe bağlı bir uyarlamadır; bu ortamda Tesseract kurulu değildir. Gelecekteki mobil uygulama Google ML Kit / Mobile Scanner çıktısındaki `ocr_text`/`barcode` değerlerini doğrudan `AnalysisRequest` içine gönderebilir.
- **Görüntü kalitesi kontrolü** (`quality.py`, isteğe bağlı Pillow/numpy): boyut, parlaklık ve keskinlik kontrolü; kötü görüntüler onayı engeller.
- **Denetim kaydı**: analiz sonuçları ham sonuç JSON'u ve neden kodlarıyla `analysis_events` tablosuna kaydedilir.

#### Karar kuralları

| Durum | Karar | `approval_allowed` |
|---|---|---|
| Net metin eşleşmesi ≥ `0.85`, aday farkı ≥ `0.12`, çelişki yok | `match` | `true` |
| Net eşleşme ancak `expected_medication_id` farklı | `mismatch` | `false` |
| Skor `0.55`–`0.85` arası, belirsiz adaylar, doz gücü çelişkisi, yalnızca etken madde, düşük OCR güveni (< `0.75`), düşük görüntü kalitesi veya barkod/metin çelişkisi | `uncertain` | `false` |
| Kullanılabilir aday yok / barkod veya metin bulunamadı | `unknown` | `false` |

Ek güvenlik kuralları:

- Doz gücü çelişkileri (örneğin kayıtlı `500 mg` ürün için OCR `1000 mg` okuyorsa) güveni `0.60` ile sınırlar ve onayı engeller.
- Barkod eşleşmesi yalnızca OCR metni güvenle farklı bir ilacı işaret etmiyorsa ve doz gücü çelişkisi yoksa geçerli sayılır.
- `approval_allowed` yalnızca tanımanın kullanıcı onayına sunulacak kadar güvenilir olduğunu gösterir; kullanıcı onayının yerini asla almaz.
- Eşik değerleri `AnalyzerConfig` ile yapılandırılabilir.

### Veritabanı (`medassist/db/`)

Yabancı anahtarları etkin SQLite şeması (`schema.sql`). Temel tablolar:

| Tablo | Amaç |
|---|---|
| `medications` | Türkçe kullanım bilgileriyle kayıtlı ilaç kataloğu |
| `medication_identifiers` | Barkod, karekod ve ilaç adı takma adları (tür başına benzersiz) |
| `patients`, `caregivers`, `caregiver_links` | Hasta ve hasta yakını kayıtları |
| `medication_schedules` | Doz, saatler (`HH:MM`), günler, başlangıç/bitiş tarihleri |
| `analysis_events` | Değiştirilemez analiz denetim kaydı: karar, güven, adaylar, nedenler, OCR/barkod girdileri |
| `intake_logs` | Kullanıcı onaylı/atlama/kaçırma kayıtları; plan ve analiz kaydına bağlanabilir |
| `alerts` | Hasta yakını bildirimleri için kuyruk (`pending`/`sent`/`failed`/`cancelled`); şu an yanlış ilaç uyarıları oluşturulur |
| `v_intake_daily` | Kullanım kayıtlarını hasta/gün/durum bazında toplayan görünüm |

Depolar (`repository.py`) CRUD ve sorgu yardımcıları sunar. `Database.initialize()` tekrar çalıştırılabilir ve `schema_migrations` tablosuna şema sürümü `1` kaydını ekler; ancak henüz tam bir ALTER tabanlı göç (migration) çalıştırıcısı değildir. Şema değişikliklerinde mevcut veritabanı dosyaları ayrıca ele alınmalıdır.

Servisler (`services.py`) katmanları birleştirir:

- `AnalysisService.analyze(request, patient_id=..., record=True)` analiz kaydını saklar ve yalnızca `mismatch` durumunda Türkçe `wrong_medication` uyarısı oluşturur.
- `IntakeService.record_intake(...)` `status="taken"` için `confirmed_by_user=True` zorunlu kılar ve `analysis_event_id` bağlantısına yalnızca onaylı `match` kayıtlarında izin verir.
- `IntakeService.adherence_summary(...)` durum bazında sayımları ve tamamlanmış (`taken`/`skipped`/`missed`) kayıtlar üzerinden `adherence_rate` değerini döndürür; `pending` kayıtlar paydaya dahil edilmez.

### Örnek veriler

`medassist/data/sample_data.json` kurgusal ilaçlar, bir hasta, bir hasta yakını ve kullanım planları içerir. Tohumlama tekrar çalıştırılabilir: ilaç veya hasta zaten varsa `seed_sample_data()` ekleme yapmaz.

## Proje yapısı

```
.
├── README.md
├── README.tr.md
├── medassist/
│   ├── cli.py
│   ├── api_server.py
│   ├── services.py
│   ├── seed.py
│   ├── models.py
│   ├── data/sample_data.json
│   ├── analyzer/
│   │   ├── engine.py
│   │   ├── matching.py
│   │   ├── models.py
│   │   ├── normalizer.py
│   │   ├── ocr.py
│   │   └── quality.py
│   └── db/
│       ├── database.py
│       ├── repository.py
│       └── schema.sql
├── mobile/
│   ├── src/app/(tabs)/
│   ├── src/components/
│   └── src/lib/
└── tests/
```

## Kapsam dışı / sonraki adımlar

- Cihazda OCR (ML Kit) entegrasyonu; mobil uygulama şimdilik görüntüleri sunucudaki isteğe bağlı Tesseract OCR'ına gönderir.
- Firebase Auth/Firestore/FCM/Cloud Functions eşitlemesi ve gerçek Telegram mesaj gönderimi.
- Arka plan hatırlatma zamanlayıcısı ve Firebase tabanlı çok cihazlı eşitleme.
- Sürüm 1 sonrası için şema göç (migration) çalıştırıcısı.
