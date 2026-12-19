# ÇAP/YDP Öğrenci Takip Otomasyonu

Selçuk Üniversitesi'nde çift ana dal (ÇAP) ve yan dal (YDP) öğrencilerinin
kabulden sonraki takibini yapan web uygulaması: protokol ders listesi, ders
denemeleri ve notlar, GANO kayıtları, yönerge kurallarına göre uyarılar,
belgeler, mesajlaşma, karar ve form çıktıları.

> Başvuru ve başvuru değerlendirmesi bu sistemin kapsamı dışındadır.
> Öğrenciler sisteme kabul edildikten sonra koordinatör tarafından eklenir.

Ayrıntılı tasarım açıklaması (mimari, veri modeli, kural motoru, güvenlik
önlemleri ve yapılan testler): [docs/TASARIM.md](docs/TASARIM.md)

## Canlı uygulama ve kaynak kod

- Canlı uygulama: https://cap-ydp-otomasyon-6eoy.onrender.com/
  (Ücretsiz sunucu bir süre kullanılmadığında uyur; ilk açılış 30-60 saniye sürebilir.)
- Kaynak kod: https://github.com/ayseceydall/cap-ydp_otomasyon

## Roller

| Rol | Ne yapabilir | Ne yapamaz |
|---|---|---|
| **Koordinatör** | Öğrenci ekler (tek tek veya CSV), protokol ve ders kataloğunu yönetir, ders/not kayıtlarını onaylar veya gerekçeyle reddeder, düzeltme ve iptal yapar, GANO girer, kural sürümü oluşturur, kural kontrolü çalıştırır, belge ister, mezuniyet/sertifika/kayıt silme kararını verir, form çıktısı alır, işlem kayıtlarını görür. | Kayıt silemez (sistemde silme yoktur; iptal ve düzeltme izli yapılır). |
| **Bölüm başkanı** | Tüm öğrencilerin durumunu, kural kontrolü sonuçlarını, protokolleri, kural sürümlerini ve **işlem kayıtlarını** (kim, ne zaman, ne yaptı, eski ve yeni değer) izler. | Hiçbir veriyi değiştiremez. Değiştirme adreslerine istek gönderirse sunucu "Erişim yok" sayfası döner. |
| **Öğrenci** | Yalnızca kendi ders listesini, denemelerini, ilerlemesini, kural kontrolü sonucunu ve belgelerini görür; ders kaydı ve not bildirimi gönderir, belge yükler, koordinatörle mesajlaşır. | Başka öğrencinin hiçbir verisini göremez. Onaylanmış kaydı değiştiremez. |

## Özellikler

**Yönerge kuralları (sabit kodlanmadı)**
- Sayısal kurallar (ör. ÇAP için 2.72 ana dal GANO sınırı, YDP için 30 AKTS)
  kodda değil, **kural sürümlerinde** tutulur. Her değerin yanında yönerge
  maddesi yazılıdır.
- Koordinatör "Kural sürümleri" ekranından yeni sürüm oluşturur. Eski sürümler
  değişmez; her kural kontrolü, o an kullanılan değerlerin kopyasıyla
  saklanır. Bu sayede yeni sürüm eski kontrolleri değiştirmez.
- Başlangıç sürümleri: **CAP-2026-01** (Çift Ana Dal Yönergesi, senato
  20.05.2026) ve **YDP-2023-01** (Yan Dal Yönergesi, senato 26.10.2023).
- Kural kontrolü her öğrenci için Uygun / Bilgi / Uyarı / Kritik sonucu ve
  dayanak maddesini gösterir. Uyarı çıkarsa öğrenci kendi panelinde görür
  (e-posta ayarlıysa bildirim de gider). Sistem uyarır, kararı koordinatör verir.

**OBİS'e hazırlık**
- OBİS bağlantısı yoktur; tüm veriler elle veya CSV ile girilir. Veri girişi
  servis katmanından (`academics/services.py`, `academics/csv_import.py`)
  geçer ve öğrenci numarası benzersiz anahtar olarak kullanılır. İleride
  OBİS'ten gelen veri aynı içe aktarma fonksiyonlarıyla işlenebilir.

**Protokol ve ders takibi**
- Protokol ders listesi, seçmeli yuvalar ve dipnot muafiyetleri CSV ile
  aktarılır (örnek: `docs/ornek_csv/`). Birlikte kullanılamayan dipnotlar
  (ör. 1 ve 3) sistemde engellenir.
- Öğrenci dersleri yalnızca katalogdan seçer (kod veya adla arayarak);
  katalogda olmayan ders için koordinatöre talep gönderir, koordinatör
  onaylarsa ders kataloğa eklenir.
- Aynı dersin her alınışı ayrı deneme olarak tutulur.
- Tamamlanan / kalan ders ve AKTS özeti öğrencide ve koordinatörde görünür.
- Koordinatör öğrencinin listesine gerekçeyle ders ekler, çıkarır, seçmeli
  yuvayı doldurur; katalogdaki ders değişiklikleri gerekçeyle kaydedilir.

**Onay, düzeltme, iptal ve geçmiş**
- Ders ve not kayıtları "Onay bekliyor" ile başlar; onaylanan kayıt kilitlenir.
  Red gerekçe ister. Yanlış not, yeni kayıtla düzeltilir (eskisi "Düzeltildi"
  olarak kalır). İptal gerekçe ister. **Hiçbir kayıt silinmez.**
- Geçmiş dönem dersleri ve öğrenciler CSV ile toplu aktarılır. Dosyada tek
  hata varsa hiçbir satır kaydedilmez ve hatalar satır numarasıyla gösterilir.
- Her önemli işlem değiştirilemez işlem kaydına yazılır; bölüm başkanı ve
  koordinatör "İşlem kayıtları" ekranında filtreleyerek görür.

**Belgeler ve mesajlaşma**
- Her öğrencinin kartında belge arşivi vardır; belgeler sürümlenir, eski
  sürümler arşivde kalır. Koordinatör öğrencinin kartına her türlü belgeyi
  (ör. yönetim kurulu yazısı) yükleyebilir.
- Koordinatör öğrenci kartına öğrencinin görmediği notlar ekler; öğrenci
  bilgilerini (ad, e-posta, program, kabul dönemi) gerekçeyle düzeltir.

**Hesaplar ve parolalar**
- Hesapları koordinatör açar; öğrenci kendi kaydını oluşturamaz.
- Koordinatörün verdiği geçici parolayla ilk girişte kullanıcı kendi
  parolasını belirlemeden sisteme devam edemez. Herkes "Parolam" menüsünden
  parolasını değiştirebilir. Parolasını unutan öğrenciye koordinatör yeni
  geçici parola verir (parola işlem kaydına yazılmaz).
- Koordinatör öğrenciden ek belge isteyebilir; öğrenci yükleyince istek
  kapanır; isteğin durumu (bekliyor, yüklendi, onaylandı, reddedildi) iki
  tarafta da görünür. Dönem sonu transkripti yüklenmeden not bildirimi
  gönderilemez; eksikse kural kontrolü de uyarır.
- Dosya kontrolü: en fazla 5 MB, yalnızca PDF/PNG/JPG, dosya imzası kontrolü,
  betik ve PDF içi zararlı yapı (JavaScript, gömülü dosya vb.) taraması.
- Mesajlar kalıcıdır, ek alabilir; yeni mesaj sayısı menüde görünür. E-posta
  ayarları girilirse yeni mesaj ve belge isteği e-postayla da bildirilir.

**Kararlar ve formlar**
- Mezuniyet (ÇAP), sertifika (YDP), kayıt silme ve kendi isteğiyle ayrılma
  kararları; karar sayısı, gerekçe ve o anki kural kontrolüyle birlikte
  saklanır.
- Yazdırılabilir karar çıktısı ve protokol ders formu (FORM01 tarzı)
  tarayıcıdan PDF olarak kaydedilebilir.

## Docker ile çalıştırma

Docker imajı uygulamayı, PostgreSQL veritabanıyla birlikte temiz bir
ortamda tek komutla kurar ve çalıştırır. Kapsayıcı her açılışta veritabanını
günceller (`migrate`) ve sentetik örnek veriyle test hesaplarını oluşturur.

### Docker bilgileri

| Bilgi | Değer |
|---|---|
| Gerekenler | [Docker Desktop](https://www.docker.com/products/docker-desktop/) (Windows/macOS) veya Docker Engine + Compose v2 (Linux) |
| Test edilen ortamlar | Windows 11 + Docker Desktop (WSL 2) ve Linux + Docker Engine 29.x, Docker Compose 5.x |
| Uygulama imajı | `cap-ydp:latest`, taban `python:3.12-slim`, Django 5.2, gunicorn |
| Veritabanı imajı | `postgres:16-alpine` |
| Portlar | Uygulama: bilgisayarda `8000` → kapsayıcıda `8000` (http://localhost:8000). PostgreSQL dışarı açılmaz, yalnızca kapsayıcılar arası `5432`. |
| Kalıcı veri | `pgdata` (veritabanı) ve `media` (yüklenen belgeler) birimleri |
| Kullanıcı | Uygulama root olmayan `uygulama` kullanıcısıyla çalışır |

### Kurulum ve çalıştırma

1. Proje klasöründe bir terminal (Windows'ta PowerShell) açın.
2. İmajı oluşturup uygulamayı başlatın:

   ```bash
   docker compose up --build
   ```

   İlk kurulum birkaç dakika sürebilir. Günlükte `Listening at: http://0.0.0.0:8000`
   satırı görününce uygulama hazırdır.
3. Tarayıcıda http://localhost:8000/giris/ adresini açın ve aşağıdaki test
   hesaplarından biriyle giriş yapın.

Ek ayar gerekmez. Yerel denemede gizli anahtar ve test hesabı parolası
`docker-compose.yml` içindeki yerel varsayılan değerlerden gelir. Kendi
değerlerinizi kullanmak isterseniz proje klasöründe `.env` dosyasına
`DJANGO_SECRET_KEY=...` ve `SUNUM_PAROLASI=...` satırlarını yazın. Bu
varsayılanlar yalnızca bilgisayarda deneme içindir; canlı ortamda kullanılmaz.

### Yerel kurulumdaki test hesapları

Tüm hesapların parolası: `Yerel-Deneme-2026!`

| Kullanıcı adı | Rol | Örnek durum |
|---|---|---|
| `demo_koordinator` | Koordinatör | Tüm yönetim ekranları, onaylar, kural sürümleri |
| `demo_baskan` | Bölüm başkanı | İzleme paneli, işlem kayıtları (yalnızca okuma) |
| `demo_ogrenci` | Öğrenci (ÇAP) | Kural kontrolü: Uygun, bir dipnot muafiyeti |
| `demo_yandal` | Öğrenci (YDP) | Kural kontrolü: Uyarı (ders almadığı dönem) |
| `demo_riskli` | Öğrenci (ÇAP) | Kural kontrolü: Kritik (GANO iki kez sınır altı) |

Bu hesaplar ve veriler sentetiktir; gerçek öğrenci bilgisi içermez.

### Diğer komutlar

| İşlem | Komut |
|---|---|
| Arka planda başlatmak | `docker compose up -d --build` |
| Otomatik testleri kapsayıcıda çalıştırmak | `docker compose exec web python manage.py test` |
| Kayıtları (log) izlemek | `docker compose logs -f web` |
| Durdurmak / yeniden başlatmak | `docker compose stop` / `docker compose start` |
| Kapsayıcıları kaldırmak (veri kalır) | `docker compose down` |
| Tüm verileri silip temiz kurulum yapmak | `docker compose down -v` ardından `docker compose up --build` |
| Örnek veri yüklemeden başlatmak | `.env` dosyasına `SUNUM_VERISI=0` ekleyin |

**Tek kapsayıcı (SQLite) ile hızlı deneme:**

```bash
docker build -t cap-ydp .
docker run --rm -p 8000:8000 -e DJANGO_SECRET_KEY=yerel-deneme-anahtari -e HTTPS_ENABLED=False -e SUNUM_VERISI=1 -e SUNUM_PAROLASI=Yerel-Deneme-2026! -v capydp_data:/app/data cap-ydp
```

`.env`, veritabanı ve yüklenen dosyalar imaja kopyalanmaz (`.dockerignore`).
`HTTPS_ENABLED=False` yalnızca bilgisayarda http üzerinden denemek içindir;
canlı ortamda HTTPS zorunluluğu ve güvenli çerezler açıktır.

### Temiz ortam testi

İmaj, daha önce hiçbir kapsayıcı veya veri bulunmayan ortamda sıfırdan
oluşturuldu: PostgreSQL 16 ile boş veritabanına tüm migration'lar uygulandı,
örnek veri yüklendi, kapsayıcı içinde 56 otomatik testin tamamı geçti, üç
rolle giriş yapılıp ana sayfalar açıldı (yetkisiz sayfada 403 "Erişim yok").
Kapsayıcı yeniden başlatıldığında veriler korundu ve örnek veri çoğaltılmadı.

## Bilgisayarda kurulum (Docker olmadan, Windows)

Gerekenler: Python 3.12 veya üstü. Proje klasöründe bir `.env` dosyası
olmalı ve en az şu satırları içermeli (anahtar rastgele, uzun bir metin olabilir):

```
DJANGO_SECRET_KEY=buraya-uzun-rastgele-bir-metin
DEBUG=True
```

```powershell
cd cap_ydp
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python manage.py migrate
python manage.py test
python manage.py runserver
```

Uygulama `http://127.0.0.1:8000/` adresinde açılır. `.env` dosyasında
`DATABASE_URL` yoksa yerel `db.sqlite3` kullanılır.

### Sunum ve test hesapları

Aşağıdaki komut yalnızca **sentetik** verilerle örnek hesaplar, protokol,
ders geçmişi ve kural kontrolleri oluşturur. Tekrar çalıştırmak güvenlidir
(var olanları çoğaltmaz).

```powershell
$env:SUNUM_PAROLASI = "Buraya-guclu-bir-parola-yazin-2026"
python manage.py sunum_verisi
```

| Kullanıcı adı | Rol | Örnek durum |
|---|---|---|
| `demo_koordinator` | Koordinatör | Tüm yönetim ekranları |
| `demo_baskan` | Bölüm başkanı | İzleme paneli, işlem kayıtları |
| `demo_ogrenci` | Öğrenci (ÇAP) | Kural kontrolü: Uygun, bir muafiyet |
| `demo_yandal` | Öğrenci (YDP) | Kural kontrolü: Uyarı (ders almadığı dönem) |
| `demo_riskli` | Öğrenci (ÇAP) | Kural kontrolü: Kritik (GANO iki kez sınır altı) |

Tüm hesapların parolası `SUNUM_PAROLASI` değeridir. Değer verilmezse komut
rastgele güçlü bir parola üretip ekrana yazar. Parolalar depoya yazılmaz.

### Canlı ortam (Render)

Ortam değişkenleri: `DJANGO_SECRET_KEY`, `DEBUG=False`, `DATABASE_URL`, `ALLOWED_HOSTS`, `HTTPS_ENABLED` (varsayılan: DEBUG kapalıysa açık),
Supabase depolama için `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`,
`AWS_STORAGE_BUCKET_NAME`, `AWS_S3_ENDPOINT_URL`, `AWS_S3_REGION_NAME`; e-posta bildirimi istenirse `EMAIL_HOST`,
`EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`. Her yayında `python manage.py migrate` çalıştırılmalıdır.

## Testler

```powershell
python manage.py test
```

56 otomatik test; kural motoru, sürümleme, yetkiler (her rol için tüm
adreslerin taranması), oturum kilitleme, CSRF, parola kuralları, dosya
yükleme güvenliği, CSV aktarımı, düzeltme/iptal ve işlem kayıtlarını kapsar.
Ayrıntı: [docs/TASARIM.md](docs/TASARIM.md).

## Veri gizliliği

Geliştirme ve testlerde yalnızca sentetik veri kullanıldı. Gerçek öğrenci
bilgileri, belgeler, parolalar ve gizli anahtarlar depoya eklenmemelidir.
