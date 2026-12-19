# Tasarım Açıklaması

ÇAP/YDP Öğrenci Takip Otomasyonu, Selçuk Üniversitesi

## 1. Kapsam ve çerçeve

- Sistem, öğrencinin ÇAP veya YDP programına **kabul edildikten sonraki**
  takibini yapar. Başvuru değerlendirmesi yapılmaz.
- Üç rol vardır: koordinatör (işlem yapar ve karar verir), bölüm başkanı
  (yalnızca izler), öğrenci (yalnızca kendi verisini görür).
- Sistem yönerge kurallarına göre **uyarır**; mezuniyet, sertifika veya kayıt
  silme kararını her zaman koordinatör verir ve gerekçesiyle kaydeder.

## 2. Mimari

| Katman | Seçim |
|---|---|
| Uygulama | Python 3.12, Django 5.2 (sunucu tarafında oluşturulan sayfalar) |
| Veritabanı | Canlıda PostgreSQL (Neon, `DATABASE_URL`), Docker'da PostgreSQL 16, geliştirmede SQLite |
| Dosya depolama | Supabase Storage (S3 uyumlu, `django-storages`) |
| Statik dosyalar | WhiteNoise |
| Yayın | Render (gunicorn) |
| Kapsayıcı | Docker imajı (`Dockerfile`, python:3.12-slim, root olmayan kullanıcı) ve `docker-compose.yml` (uygulama + PostgreSQL 16) |

Django uygulamaları:

| Uygulama | Görev |
|---|---|
| `accounts` | Kullanıcı ve rol, giriş, giriş denemesi kilidi, rol denetimi (`permissions.role_required`), Türkçe hata sayfaları, bildirim |
| `students` | Öğrenci kartı, öğrenci listesi, öğrenci paneli, bölüm başkanı izleme paneli, ortak arayüz şablonları |
| `academics` | Ders kataloğu, dönemler, protokoller, öğrenci ders listesi, denemeler, not bildirimleri, GANO kayıtları, kural sürümleri, kural motoru, kararlar, CSV aktarımı, form çıktıları |
| `documents` | Belge yükleme, sürümleme, belge isteği, dosya güvenlik denetimi |
| `messaging` | Kalıcı mesajlaşma, ekler, okunmamış sayısı |
| `auditlog` | Değiştirilemez işlem kaydı ve görüntüleme ekranı |

İş kuralları görünümlerde değil, ayrı modüllerdedir:
`academics/rules.py` (kural motoru), `academics/progress.py` (ilerleme
hesabı), `academics/services.py` (ekle/çıkar, muafiyet, düzeltme, iptal,
karar), `academics/csv_import.py` (toplu aktarım). Her servis işlemi tek
veritabanı işlemi (transaction) içinde yapılır ve işlem kaydı yazar.

### OBİS'e hazırlık

Sistem OBİS'e bağlı değildir. Ancak her veri girişi tek yerden geçer:
`academics/services.py` (tek tek giriş) ve `academics/csv_import.py`
(toplu giriş). Öğrenci numarası (`student_no`) benzersizdir ve içe aktarma
bu anahtarla çalışır. İleride OBİS'ten alınan veri aynı fonksiyonlara
verilerek, doğrulama ve işlem kaydı kurallarından geçirilerek eklenebilir.

## 3. Veri modeli

Ana tablolar ve ilişkiler:

- **User** (rol: koordinatör / öğrenci / bölüm başkanı)
  → **StudentProfile** (öğrenci no, program türü ÇAP/YDP, kabul yılı ve
  dönemi, durum, GANO, bağlı protokol)
- **Protocol** (kod, program türü, ana dal, ÇAP/YDP bölümü)
  → **ProtocolItem** (sıra, ders veya seçmeli yuva, AKTS, dipnotlar)
  → **ProtocolExemption** (dipnot no, ana dal dersi, muaf sayılan ders,
  birlikte kullanılamaz grubu)
- **Course** (ders kataloğu), **AcademicTerm** (akademik yıl + Güz/Bahar/Yaz)
- **StudentRequiredCourse**: öğrencinin ders listesi satırı (protokol
  satırından gelir; ders veya doldurulmamış seçmeli yuva; listeden
  çıkarılınca durumu "Listeden çıkarıldı" olur, silinmez)
- **CourseAttempt**: bir dersin bir dönemde alınışı. Her alınış ayrı satırdır.
  Onay durumu ve akademik durum (Geçti / Kaldı / Muaf …) ayrıdır.
- **GradeSubmission**: not bildirimi. Düzeltmede eski kayıt "Düzeltildi
  (geçersiz)" olur, yenisi eskisine bağlanır.
- **GpaRecord**: dönem bazında ana dal ve ÇAP/YDP GANO'su (değiştirilemez;
  aynı dönem için yeni kayıt düzeltme gerekçesi ister)
- **AcademicRuleVersion**: program türü, sürüm kodu, geçerlilik tarihleri,
  kurallar (JSON: `{"anahtar": {"value": ..., "article": "Md. ..."}}`)
- **RuleCheckRun** / **RuleCheckResult**: bir kontrolün tarihi, kullanılan
  sürüm, genel sonucu; her kural için kullanılan değer, gözlenen değer,
  seviye, mesaj ve madde (kopya olarak saklanır)
- **CoordinatorNote** (öğrenci kartındaki iç not; öğrenci görmez,
  değiştirilemez ve silinemez)
- **CourseRequest** (katalogda olmayan ders için öğrenci talebi; onaylanınca
  **Course** oluşturulur)
- **StudentExemption**, **StudentDecision** (karar türü, karar sayısı, tarih,
  gerekçe, önceki/yeni durum, ilgili kural kontrolü)
- **StudentDocument** (sürüm, önceki sürüm, onay durumu),
  **DocumentRequest** (istenen belge, son tarih, durum)
- **Message** (gönderen, alıcı, konu, metin, ek, okundu bilgisi)
- **AuditLog** (yapan, işlem türü, kayıt türü ve no, açıklama, eski
  değerler, yeni değerler, gerekçe, adres, zaman)
- **LoginAttempt** (kullanıcı adı, IP, başarılı mı, zaman)

Değiştirilemezlik: `AuditLog`, `GpaRecord`, `RuleCheckRun`,
`RuleCheckResult`, `StudentExemption`, `StudentDecision`, `CoordinatorNote` modellerinde
`save()` var olan kaydı güncellemeyi, `delete()` ve toplu
`update()/delete()` işlemlerini reddeder. Yönetim panelinde silme kapalıdır.

## 4. Kural motoru ve sürümleme

1. Kural tanımları (`RULE_DEFINITIONS`) yalnızca **hangi kuralların
   olduğunu** ve türünü bilir; sayısal değer içermez.
2. Değerler ve madde numaraları `AcademicRuleVersion` kaydından okunur.
   Kontrol tarihinde geçerli olan en yeni sürüm kullanılır.
3. Koordinatör yeni sürümü önceki sürümden kopyalayarak oluşturur; her
   değer için madde zorunludur. Kayıtlı sürüm düzenlenemez.
4. Kontrol sonucu, kullanılan değerlerin kopyasıyla saklanır. Yeni sürüm
   eski kontrollerin sonucunu değiştirmez; yeni kontrol yeni sürümle yapılır.

ÇAP kuralları (CAP-2026-01): ana dal GANO sınırı 2.72 ve bir defalık alt
sınır 2.50 (Md. 9(1)(e)), en fazla bir düşüş, üst üste ders alınmayan dönem
sayısı (Md. 9(1)(d)), azami süre 7 yıl (Md. 8(1)(d), 9(1)(g)), diploma için
ana dal GANO'su 2.72 (Md. 8(1)(c)).

YDP kuralları (YDP-2023-01): ana dal GANO'su 2.30 (Md. 7(5)), yan dal
GANO'su 2.00 ve üst üste dönem sayısı (Md. 7(6)), ders alınmayan dönem
(Md. 7(4)), 30 AKTS ve 6 ders (Md. 5(1)(g)), sertifika GANO'su (Md. 7(8)).

Dönem sonu transkripti: tamamlanmış dönemler için onaylı transkript belgesi
yoksa kontrol "Uyarı" verir.

### Yönergelerde bulunan çelişki ve belirsizlikler

1. ÇAP Yönergesi Md. 9(1)(e): "bir defaya mahsus 2.50'nin altına
   düşebilir" ifadesi alt sınır koymuyor; YÖK yönetmeliğindeki karşılığı
   "2.50'ye kadar düşebilir". Sistem 2.50'yi alt sınır olarak uygular.
2. BM Çift Anadal Rehberi (Şubat 2025) eski madde numaralarına atıf yapıyor.
3. Rehber 100'lük (70/65), yönerge 4'lük (2.72/2.50) değer veriyor; sistem
   4'lük kullanır.
4. 20.05.2026 değişikliğinin hangi dönemden uygulanacağı yazmıyor; sürümün
   geçerlilik başlangıcı 20.05.2026 alındı.
5. ÇAP'tan ayrılan öğrenciye "döneme bakılmaksızın" yan dal hakkı (ÇAP
   Md. 8(1)(g)) ile Yan Dal Yönergesi Md. 5(1)(ç)'deki dönem sınırı uyumsuz.
6. EEM→BM protokolünde: sürüm/tarih yok; dipnot 4–5 ve 6–9 aynı seçmeli
   grubundan olduğu hâlde yalnızca 1–3 için "birlikte kullanılamaz" yazıyor;
   BM teknik seçmeli listesi protokolde yok; 240 AKTS şartı ana dal
   müfredatı olmadan doğrulanamıyor.

## 5. Testler

`python manage.py test` ile 56 otomatik test çalışır. **Sonuç: 56 testin 56'sı geçiyor** (hem bilgisayarda hem Docker kapsayıcısında).

| Alan | Neyi doğrular |
|---|---|
| Kural motoru (`academics/tests.py`) | ÇAP/YDP eşikleri, bir defalık düşüş, ikinci düşüşte kritik sonuç, ders alınmayan dönemler, azami süre, sertifika/diploma koşulları, eksik transkript uyarısı |
| Sürümleme | Yeni sürüm eski kontrol sonucunu değiştirmez; kayıtlı sürüm ve sonuçlar güncellenemez/silinemez; madde zorunlu |
| İş akışları | Protokol uygulama, ders ekle/çıkar, seçmeli yuva, dipnot muafiyeti ve birlikte kullanılamaz kısıtı, deneme iptali, not düzeltme, kararlar |
| CSV | Protokol, öğrenci ve ders geçmişi aktarımı; hatalı dosyada hiçbir satırın kaydedilmemesi; Türkçe karakter ve ayraç farkları |
| Yetki (`accounts/tests.py`) | Tüm adresler her rolle taranır, hiçbiri sunucu hatası vermez; girişsiz kullanıcı giriş sayfasına gider; öğrenci başkasının sayfasını göremez; bölüm başkanı hiçbir değiştirme adresine POST yapamaz; Türkçe 403/404 sayfaları |
| Hesaplar | İlk girişte parola değiştirme zorunluluğu, zayıf yeni parolanın reddi, geçici parola üretiminin işlem kaydına parolasız yazılması, öğrenci bilgisi düzeltmesinin gerekçe zorunluluğu ve eski/yeni değer kaydı |
| Oturum | 5 hatalı denemede kullanıcı kilidi, CSRF zorunluluğu, zayıf/yaygın parola reddi, rol bazlı yönlendirme |
| Dosyalar (`documents/tests.py`) | Boyut, uzantı, sahte imza, betik içeren görsel, JavaScript içeren PDF reddi; sürümleme; belge isteğinin kapanması; mesaj eklerinin tahmin edilemez adla saklanması |
| Notlar ve talepler | Koordinatör notunu öğrenci göremez, başkan göremez ekleyemez, not silinemez; katalogda olan ders için talep reddedilir, gerekçesiz ret kabul edilmez, onay dersi kataloğa ekler |
| İşlem kaydı (`auditlog/tests.py`) | Kayıtlar değiştirilemez/silinemez; bölüm başkanı eski→yeni değerleri Türkçe görür; kural sürümü değişikliği Türkçe kural adı ve yönerge maddesiyle gösterilir; öğrenci göremez |

### Temiz ortamda kurulum testi (Docker)

Docker imajı sıfırdan oluşturuldu ve `docker compose` ile boş bir
PostgreSQL 16 veritabanına bağlanarak çalıştırıldı: tüm migration'lar
uygulandı, sentetik örnek veri yüklendi, kapsayıcı içinde 56 testin tamamı
geçti, üç rolle giriş yapılıp ana sayfalar açıldı. `manage.py check --deploy`
yalnızca bilinçli olarak kapalı bırakılan HSTS alt alan adı/preload
uyarılarını verdi (alan adı onrender.com'a ait olduğu için). Kapsayıcı
yeniden başlatıldığında veri korundu. Tek kapsayıcılı SQLite kullanımı da
denendi.

## 6. Güvenlik önlemleri

| Tehdit | Önlem |
|---|---|
| Yetkisiz erişim | Her görünümde sunucu tarafında `role_required`; öğrenci sorguları her zaman kendi kaydıyla sınırlı; yetkisiz istekte Türkçe "Erişim yok" (403), olmayan kayıtta "Sayfa bulunamadı" (404). Menüde gizlemek tek önlem değildir. |
| Kaba kuvvet ile parola deneme | Kullanıcı adı başına 5, IP başına 20 hatalı denemede 15 dakika kilit; denemeler kaydedilir |
| Geçici parolanın kalıcı olması | Koordinatörün açtığı hesapta ilk girişte parola değiştirme zorunlu (`ForcePasswordChangeMiddleware`); unutulan parola için koordinatör tek seferlik gösterilen geçici parola üretir |
| Zayıf parola | En az 10 karakter, yaygın parola listesi, yalnızca rakam ve kullanıcı bilgisine benzerlik reddi |
| Oturum çalınması | Oturum 2 saat, tarayıcı kapanınca biter; HttpOnly, SameSite; canlıda Secure çerez ve HSTS |
| CSRF | Django CSRF koruması tüm formlarda; Türkçe CSRF hata sayfası |
| Tıklama hırsızlığı, içerik türü | `X-Frame-Options: DENY`, `nosniff`, referrer politikası |
| Zararlı dosya | 5 MB sınırı, uzantı + dosya imzası, betik izi taraması, PDF'te JavaScript/gömülü dosya/otomatik eylem reddi; dosyalar rastgele (UUID) adla saklanır |
| Bilgi sızıntısı | Canlıda `DEBUG=False`; ham hata metni yerine Türkçe hata sayfaları; gizli anahtarlar ortam değişkeninde; işlem kaydına parola yazılmaz |
| Veri kaybı / iz bırakmadan değişiklik | Silme yok; iptal ve düzeltme gerekçeli; değiştirilemez işlem kaydı |

### Yapılan sızma denemeleri (kendi test ortamımızda, sentetik veriyle)

| Deneme | Sonuç |
|---|---|
| Öğrenci hesabıyla başka öğrencinin `/akademik/ogrenci/<no>/`, `/akademik/kontrol/<no>/`, belge indirme adreslerini açma | 403 Erişim yok |
| Bölüm başkanı hesabıyla not onaylama, kural sürümü oluşturma, karar verme formlarına doğrudan POST | 403 Erişim yok, veri değişmedi |
| Girişsiz olarak yönetim adreslerini açma | Giriş sayfasına yönlendirme |
| CSRF jetonu olmadan form gönderme | 403, Türkçe açıklama |
| Aynı kullanıcıya art arda hatalı parola | 5. denemeden sonra 15 dakika kilit |
| `.exe` dosyasını `.pdf` adıyla yükleme, içine `<script>` gömülmüş PNG, `/JavaScript` içeren PDF | Hepsi reddedildi |
| Olmayan kayıt numarasıyla adres açma | 404 Türkçe sayfa, teknik ayrıntı yok |
| Onaylanmış notu değiştirme, işlem kaydını silme | Mümkün değil (yalnızca gerekçeli düzeltme) |

Bu denemelerin çoğu otomatik testlere dönüştürülmüştür (bkz. 5. bölüm).

## 7. Arayüz

- Selçuk Üniversitesi renkleri: lacivert (`#0b2a5b`) ve sarı (`#f2b705`),
  tüm sayfalarda tek stil dosyası (`students/templates/students/_styles.html`).
- Tüm metinler Türkçe; durumlar kod yerine Türkçe etiketle gösterilir.
- Boş listelerde açıklayıcı mesaj; telefonda geniş tablolar yana kayar.
- Yazdırma çıktıları (`print_base.html`) menüsüz, A4'e uygun.

## 8. Gereksinimlerin karşılanması

| Gereksinim | Nasıl karşılandı | Nerede (ekran / modül) | Doğrulama |
|---|---|---|---|
| Kabul sonrası ÇAP/YDP öğrenci takibi | Öğrenci kartı: protokol ders listesi, denemeler, GANO geçmişi, uyarılar, belgeler, notlar, kararlar | Öğrenciler → Ayrıntı (`academics/views.py`) | İş akışı testleri |
| Yönerge kuralları koda gömülmemeli, sürümlenmeli | Sayısal kurallar kural sürümlerinde, her değerin yanında yönerge maddesi; yeni sürüm eski sürümü ve geçmiş kontrolleri değiştirmez | Kural ayarları (`academics/rules.py`, `AcademicRuleVersion`) | Sürümleme testleri |
| Kurallara göre uyarı üretimi | Kural kontrolü Uygun / Bilgi / Uyarı / Kritik sonucu ve dayanak maddesi üretir, uyarı öğrenciye bildirilir; karar koordinatördedir | Öğrenci kartı → Uyarılar, Öğrenci paneli | Kural motoru testleri |
| Rol bazlı yetki (koordinatör, bölüm başkanı, öğrenci) | Her görünümde sunucu tarafında `role_required`; öğrenci yalnızca kendi verisini görür; başkan yalnızca okur | `accounts/permissions.py` | Tüm adreslerin her rolle taranması |
| Bölüm başkanının denetimi | Değiştirilemez işlem kayıtları: kim, ne zaman, ne yaptı, eski ve yeni değer, gerekçe | İşlem kayıtları (`auditlog`) | İşlem kaydı testleri |
| Veri silinmemeli | Silme yok; iptal ve düzeltme gerekçeli ve izli; yönetim panelinde silme kapalı | `academics/services.py` | Düzeltme/iptal testleri |
| Ders ve not onay süreci | Öğrenci kayıt ve not bildirimi gönderir, koordinatör onaylar veya gerekçeyle reddeder; onaylanan kayıt kilitlenir | Ders onayları, Not onayları | İş akışı testleri |
| Katalogda olmayan ders | Öğrenci talep açar, koordinatör onaylarsa ders kataloğa eklenir | Ders kataloğu → Öğrenci ders talepleri | Talep testleri |
| Toplu veri girişi | Öğrenci, ders geçmişi ve protokol CSV ile aktarılır; hatalı dosyada hiçbir satır kaydedilmez | CSV ile öğrenci/geçmiş aktar, Protokoller | CSV testleri |
| Belge yönetimi | Belge isteği, yükleme, onay/ret, sürümleme, belge arşivi; dosya güvenlik denetimi | Belge onayları, Belgelerim | Dosya testleri |
| İletişim | Kalıcı mesajlaşma, ekler, okunmamış sayısı | Mesajlar | Mesaj eki testleri |
| Kararlar ve resmî çıktılar | Mezuniyet, sertifika, kayıt silme kararları; yazdırılabilir karar ve protokol formu | Öğrenci kartı → Karar gir | Karar testleri |
| Hesap ve parola güvenliği | Giriş kilidi, güçlü parola kuralları, ilk girişte parola değiştirme, geçici parola | Giriş, Parolam | Oturum ve hesap testleri |
| Türkçe ve kurumsal arayüz | Tüm metinler Türkçe, Selçuk lacivert-sarı teması, telefona uyumlu tablolar | Tüm ekranlar | Elle kontrol |
| Kurulum ve taşınabilirlik | Docker imajı ve `docker-compose.yml` (uygulama + PostgreSQL 16); temiz ortamda kurulum testi | `Dockerfile`, README | Kapsayıcı içinde 56/56 test |
| Canlı yayın | Render (gunicorn, WhiteNoise), Neon PostgreSQL, Supabase dosya depolama | https://cap-ydp-otomasyon-6eoy.onrender.com/ | Canlı sitede üç rolle giriş |
