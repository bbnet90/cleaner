# Karar günlüğü

Kodlama sırasında aşağıdaki kararlar değişmez. Değişmesi gerekirse önce bu dosyaya gerekçesiyle yazılır.

## Sabit kararlar

| Konu | Karar |
| --- | --- |
| Depo / paket adı | Depo `cleaner`, Python paketi ve komut `supurge` |
| Hedef sistem | Fedora 41 ve üzeri (dnf5) |
| Python | 3.11 ve üzeri |
| Bağımlılıklar | Yalnızca `textual` ve `psutil` |
| Kurulum | `pipx` ile |
| Çöp kutusu | Yalnızca `~/.local/share/Trash` (FreeDesktop kuralı, kendi yöneticimiz). Diğer disklerdeki çöp kutuları ilk sürümde yok |
| Çöpe taşıma başarısız (farklı disk, izin) | Dosya atlanır ve raporlanır, kopyalayıp silme yok |
| Yaş ölçütü | Dosyada son değiştirilme, klasörde içindeki en yeni öğe, çöp kutusunda `DeletionDate`. Tam eşik değeri "eski" sayılır (yaş >= gün) |
| Okunamayan tarih ya da alt klasör | Yaş bilinmiyor sayılır, öğe silinmez |
| Klasör silme | Yaş filtreli kurallar yalnızca dosyaları siler, boşalan alt klasörleri temizler, kural kökü korunur |
| Sembolik bağlantılar | Takip edilmez, bağlantının kendisi işlenir |
| Disk sınırı | Taramalar başka bir dosya sistemine geçmez |
| Büyük dosya eşikleri | 100 MB, 500 MB, 1 GB (varsayılan 500 MB). Yaş: hepsi, 3, 6, 12 ay |
| Büyük dosya eylemi | Yalnızca çöp kutusuna taşıma |
| Büyük dosya birimleri | `node_modules`, `.venv`, `venv` tek öğe sayılır. `.git` atlanır |
| Artık klasör tespiti | Tahmin etiketli, varsayılan kapalı, çöp kutusuna taşınabilir |
| Sudo | Şifre yalnızca tarama bitip silme başlamadan hemen önce, yalnızca sudo kuralı seçiliyse, maskeli kutudan istenir. Şifre stdin ile sudo'ya verilir, günlüğe yazılmaz. Komutlar `sudo -n` ile çalışır, iş bitince yetki kapatılır |
| Sudo kuralları raporda | Tahmini boyut ve çalışacak komut gösterilir (dosya listesi çıkmaz) |
| Komut güvenliği | Yalnızca kural dosyasındaki argüman listeleri çalışır. İzinli komutlar: `dnf`, `flatpak`, `journalctl` |
| Crash raporları, Ollama | Yalnızca raporlama |
| Günlük | `~/.local/state/supurge/runs/`, son 30 çalışma |
| Kilit | `~/.local/state/supurge/lock` |
| Ayar yolları | `~/.config/supurge/user_rules.toml`, `settings.toml` |
| Arayüz dili | Türkçe, metinler tek dosyada |

## Güvenlik katmanları (hiçbir aşamada gevşetilmez)

1. Dry-run varsayılan.
2. İzin verilen kökler: ev klasörü, `/tmp`, `/var/tmp`, `/var/cache`.
3. Çıplak ve çok geniş yol reddi (`/`, `~`, `/var/cache`, ev klasörünün kendisi vb.).
4. Korumalı klasörler (`.ssh`, `.gnupg`, `.mozilla`, `.config/Code/User` vb.) ve kullanıcının `never_touch` listesi.
5. Sembolik bağlantı üzerinden dışarı çıkış reddi.
6. Her eylemden önce yeniden doğrulama.
7. Kullanıcı dosyaları önce çöp kutusuna.
8. Çöp kutusu temizliği yalnızca çalışma başındaki listeye dokunur.
9. Kilit dosyası, ikinci kopya açılmaz.
10. Sudo ayrı adım, uygulama root olarak çalışmaz.

## Aşamalar ve durum

| # | Aşama | Durum |
| --- | --- | --- |
| 1 | Çekirdek: `models`, `rules`, `safety`, `age` | Tamamlandı |
| 2 | Tarama ve rapor: `scanner`, `openfiles`, `report` | Tamamlandı |
| 3 | Güvenli eylemler: `trashmgr`, `actions`, `runlog`, kilit | Tamamlandı |
| 4 | Durum makinesi ve iş kuyruğu | Tamamlandı (gerçek sudo doğrulaması Aşama 6'da) |
| 5 | Arayüz | Tamamlandı (236 toplam (236 geçti, 0 atlandı); gerçek Fedora kabul testi açık) |
| 6 | Sudo kuralları | Kodlandı, gerçek Fedora doğrulaması açık |
| 7 | Büyük dosyalar | Bekliyor |
| 8 | Artık klasörler | Bekliyor |
| 9 | Cila ve paketleme | Bekliyor |

### Aşama 1 notları

- Veri modellerinden `Rule`, `Item`, `ScanResult`, `Action`, `Plan`, `Settings` tanımlı. `Selection`, `TrashSnapshot` ve `RunRecord` kendi aşamalarında (3 ve 4) eklenir.
- `safety` modülü hem kural yollarını (yükleme anında) hem eylem yollarını (eylemden hemen önce) doğrular.
- Okunamayan alt klasör bulunan klasörün yaşı bilinmiyor sayılır, böylece yanlışlıkla silinmez.

### Aşama 2 notları

- Boyutlar diskte kaplanan alandır (blok bazlı), `du` ile uyumludur.
- Yalnızca normal dosyalar ve bağlantılar öğe sayılır. Socket, pipe ve aygıt dosyaları atlanır.
- Joker içeren kurallarda kapsam kökü jokerden önceki klasördür (örn. `~/.cache/*` için `~/.cache`), böylece kök klasör eylem öncesi doğrulamada korunur.
- Kök sembolik bağlantıysa kural o yolu atlar ve uyarı verir. Başka dosya sistemine geçilmez.
- Çöp kutusunda atılma tarihi okunamayan öğe atlanır ve sayılır, bilgisiz dosya silinmez.
- Komut kurallarında dosya listesi çıkmaz. Boyut tahmini: `dnf` için `/var/cache/libdnf5` ve `/var/cache/dnf`, `journalctl` için `/var/log/journal` (yaşa göre). Okunamıyorsa "yetkiyle hesaplanır" notu düşülür.
- `Item` modeline `scope_root` ve `trash_info`, `ScanResult` modeline `size_known`, `command_preview` ve `notes` alanları eklendi.
- Açık dosya denetimi tek bir anlık görüntü (snapshot) ile yapılır, eylem öncesi yeniden doğrulama 3. aşamada eklenecek.
- `supurge report` komutu hiçbir şey silmez, aşama doğrulaması için kullanılır.
- Test notu: sahte ev klasörü `/tmp` altında olamaz, çünkü `/tmp` kuralı korumalı klasörleri kapsayacağı için reddedilir.

### Aşama 3 notları

- `paths` ile durum, yapılandırma, kilit ve çöp kutusu yolları tek yerde tanımlandı.
- `RunLock`, `fcntl.flock` ile ikinci Süpürge örneğini engeller. Kilit dosyası `0600`, üst klasör `0700` izinleriyle oluşturulur.
- `RunLog` JSONL günlüklerini oluşturur; günlük açılamaz veya yazılamazsa eylem başlamaz. Çöp kutusu taşımaları geri alma için eşzamanlı diske yazılır ve eski günlükler sınırlandırılır.
- `actions` planları güvenli sırada yürütür: doğrudan silme, çöp kutusuna taşıma, izinli komut, en son çöp kutusu temizliği. Her dosya eylemden hemen önce tekrar doğrulanır.
- Farklı dosya sistemi taşıması atlanır; kopyala-sil geri dönüşü yoktur. İptal edildiğinde o anki öğe tamamlanır, kalan öğeler atlanır.
- `undo_run` günlükteki çöp kutusu kayıtlarını ters sırayla geri yükler. Doğrudan silme ve komutlar geri alınamaz.
- `tests/test_actions.py` ve `tests/test_lock.py` eklendi. Bu aşamadaki test kapsamı, sonraki aşamalarda eklenen orkestrasyon ve arayüz testleriyle genişletildi.
- Gerçek Fedora makinesinde temizlik denemesi yapılmadı. Kullanıcı makinesi doğrulaması, sahte klasör kontrolü ve rapor incelemesi sonraki kabul adımı olarak açık kalır.

### Aşama 4 — durum makinesi ve iş kuyruğu kararları

Aşağıdaki geçiş tablosu kullanıcı tarafından 2026-12-03 tarihinde sağlanmıştır. Durum makinesi yalnızca bu olayları ve koşulları kabul eder; tabloda olmayan geçişler reddedilir.

#### Üst düzey durum geçişleri

| Durum | Olay | Sonraki durum | Not |
| --- | --- | --- | --- |
| BAŞLANGIÇ | kilit alındı | KURALLAR_YÜKLENİYOR | Kilit yoksa ikinci kopya olarak çıkar |
| KURALLAR_YÜKLENİYOR | varsayılan kurallar geçerli | TARANIYOR | Kullanıcı kuralları hatalıysa uyarıyla devam |
| KURALLAR_YÜKLENİYOR | varsayılan dosya bozuk | ÇIKIŞ | Kilit bırakılır |
| TARANIYOR | tarama bitti | HAZIR | Arka planda çalışır, ilerleme canlı |
| TARANIYOR | kullanıcı iptal etti | HAZIR | Bulunanlar gösterilir |
| HAZIR | seçim ya da yaş değişti | HAZIR | Toplam yeniden hesaplanır |
| HAZIR | raporla | RAPORLANIYOR | Hiçbir şeye dokunulmaz |
| RAPORLANIYOR | kapat | HAZIR | |
| HAZIR | temizle, seçim boş değil | ONAY_PANELİ | Seçim boşsa uyarı gösterilir |
| HAZIR | yeniden tara | TARANIYOR | |
| ONAY_PANELİ | iptal | HAZIR | |
| ONAY_PANELİ | onayla, sudo kuralı seçili | ŞİFRE_DOĞRULAMA | Şifre kutusu aynı panelde |
| ONAY_PANELİ | onayla, sudo kuralı yok | ÇALIŞTIRILIYOR | |
| ŞİFRE_DOĞRULAMA | doğru şifre | ÇALIŞTIRILIYOR | |
| ŞİFRE_DOĞRULAMA | yanlış şifre, 3 denemeden az | ŞİFRE_DOĞRULAMA | Kutu hata gösterir |
| ŞİFRE_DOĞRULAMA | 3 yanlış ya da iptal | ONAY_PANELİ | Sudo kuralları bu çalışma için seçimden çıkarılır |
| ÇALIŞTIRILIYOR | tüm eylemler bitti | ÖZET | Yetki kapatılır |
| ÇALIŞTIRILIYOR | iptal | ÖZET | Çalışan eylem biter, kalanlar atlanır |
| ÇALIŞTIRILIYOR | günlük yazılamadı | ÖZET | Hiçbir şey silinmeden önce olursa çalışma başlamaz |
| ÖZET | geri al | ÖZET | Yalnızca çöp kutusuna taşınanlar geri gelir |
| ÖZET | yeniden tara | TARANIYOR | |
| ÖZET | çık | ÇIKIŞ | Kilit bırakılır |

#### Eylem alt durumları

Her eylem şu sırayı izler: `BEKLİYOR → YENİDEN_DOĞRULANIYOR → ÇALIŞIYOR → BİTTİ | ATLANDI | HATA`. Yeniden doğrulama aşamasında yol güvenlik denetimi ve gerekiyorsa açık dosya denetimi yapılır. Açık dosya snapshot'ı tarama sonrasındaki eski görüntüden alınmaz; eylem kuyruğu başlamadan hemen önce yenilenir.

#### Orkestrasyon kararları

- Uygulama kilidi başlangıçta alınır ve ÇIKIŞ durumuna geçerken bırakılır. Varsayılan kural dosyası bozuksa kilit bırakılarak çıkılır.
- Varsayılan kuralların yüklenmesi başarısızsa uygulama devam etmez. Kullanıcı kuralı hataları `load_rules` uyarıları olarak raporlanır ve geçerli kurallarla devam edilir.
- Tarama arka plan iş parçacığında çalışır; ilerleme ve iptal `threading.Event`/callback üzerinden iletilir.
- Seçim ve yaş değişiklikleri yalnızca HAZIR durumunda kabul edilir; toplam rapordan yeniden hesaplanır.
- Raporlama salt okunurdur; rapor panelini kapatmak HAZIR durumuna döner.
- Eylem kuyruğu sıralıdır. Eylem yürütülmeden önce açık dosya snapshot'ı yenilenir ve `execute_plan`'a verilir.
- Günlük, eylem kuyruğuna başlamadan önce oluşturulur. Günlük oluşturulamıyorsa hiçbir eylem çalıştırılmaz.
- İptal çalışan eylemin tamamlanmasına izin verir; `execute_plan` kalan öğeleri atlar.
- Yetki/sudo doğrulaması ve Textual arayüzü bu aşamanın kapsamı değildir; Aşama 6 ve 5'te bağlanacaktır. Durum makinesi bu aşamaların durumlarını ve geçişlerini tanır.


#### Aşama 4 uygulama notları

- `app/state.py` üst düzey durumları, olayları, parola deneme sayısını ve eylem alt durum geçişlerini saf/veri odaklı olarak uygular. Tanımlanmayan geçişler reddedilir.
- `actions.execute_plan`, her hedef için `BEKLİYOR → YENİDEN_DOĞRULANIYOR → ÇALIŞIYOR → BİTTİ | ATLANDI | HATA` bildirimlerini callback ile verir. UI callback hatası güvenli eylem kuyruğunu durdurmaz.
- `app/orchestrator.py` kilidi alır, kuralları yükler, taramayı tek iş parçacıklı arka plan havuzuna verir ve rapor/seçim/yaş akışını yönetir.
- Tarama tamamlandığında rapor için bir açık dosya snapshot'ı alınır. Temizleme kuyruğu başlatılırken bu snapshot kullanılmaz; eylemden hemen önce yeni snapshot alınır ve yürütücüye aktarılır.
- Çalışma günlüğü oluşturulamadan eylem planı yürütülmez. İptal sinyali `execute_plan`'a iletilir; mevcut öğe bitirilir, kalanlar atlanır.
- Sudo doğrulama durumları ve üç deneme sınırı durum makinesinde vardır. Gerçek parola doğrulaması ve yetki aktarımı Aşama 6 kapsamındadır; bu nedenle orkestratör sudo komutlarını henüz yürütmez.
- Textual arayüzü Aşama 5 kapsamındadır; bu aşama arayüzden bağımsız orkestrasyon API'sini sağlar.
- Testler: `tests/test_state.py` ve `tests/test_orchestrator.py`; eylem alt durum callback'leri de `tests/test_actions.py` içinde doğrulanır. Bu aşamadaki test kapsamı, Aşama 5'teki arayüz testleriyle genişletildi.


### Aşama 5 — Textual arayüzü

- Ana komut arayüzü başlatır; supurge ui aynı arayüzü açıkça açar. Salt okunur supurge report komutu korunur.
- Tarama, orkestratörün tek iş parçacıklı tarama havuzunda yürür; arayüz tarama/eylem sırasında yanıt vermeye devam eder.
- Kural seçimi, yaş filtresi, toplam boyut ve öğe sayısı canlı rapordan güncellenir.
- Ayrıntılı rapor salt okunur ekranda açılır. Temizlikten önce seçili kural/öğe sayısı ve boyut gösterilerek açık onay alınır.
- Eylem durumları ve ilerleme arayüzde gösterilir. İptal mevcut öğeyi bitirir ve kalan kuyruğu atlar.
- Özet ekranı tamamlanan/atlanan/hatalı öğeleri, açılan ve çöp kutusuna taşınan alanı gösterir. Geri alma yalnızca çöp kutusu hareketleri için sunulur.
- Arayüz kapanırken tarama iptal edilir; çalışan dosya eylemi kesilmez, tamamlanması beklenir ve çalışma kilidi bırakılır.
- Sudo isteyen kurallar için gerçek parola doğrulaması henüz yoktur. Aşama 6'ya kadar bu kurallar kullanıcı onayıyla o çalışmadan çıkarılır; sudo komutu çalıştırılmaz.
- İlk GitHub Actions denemesinde Textual VerticalScroll içe aktarım yeri hatalı bulundu ve düzeltildi. Son CI doğrulaması: Python 3.11 üzerinde **236 toplam (236 geçti, 0 atlandı)**.
- Otomatik UI testi uygulamanın oluşturulmasını ve kapanış temizliğini doğrular. Gerçek terminal boyutları, etkileşimli kullanım ve Fedora makinesinde güvenli kabul testi ayrıca yapılmalıdır.


### Aşama 6 — sudo güvenliği

- Sudo doğrulaması `core/privilege.py` içinde, arayüzden bağımsızdır. Parola yalnızca `sudo -S -p "" -v` stdin akışına verilir; stdout/stderr toplanmaz. Boş, satır sonu veya NUL içeren parola girdisi reddedilir.
- Parola doğrulandıktan sonra yetkili komutlar parola almadan `sudo -n` ile çalıştırılır. Sudo gerektiren planlar doğrulanmış yetki olmadan hem plan doğrulamasında hem komut yürütücüsünde reddedilir.
- İzin listesi `dnf`, `flatpak`, `journalctl` ile sınırlıdır; komutlar argüman listesi olarak çalışır, kabuk kullanılmaz.
- Maskeli Textual parola ekranı en fazla üç deneme sunar. İptal veya üç başarısız deneme, sudo kurallarını o çalışma için dışarı alır; kalan işlemler için ayrı bir onay gerekir.
- Her yeni temizlik oturumunda önceki sudo dışlama ve deneme durumu sıfırlanır. Uygulama root olarak başlatılmayı reddeder.
- Yürütme tamamlandığında veya hata ile sonlandığında `sudo -k` ile kimlik doğrulama timestamp'i kapatılmaya çalışılır. Parola hiçbir günlük alanına yazılmaz.
- Otomatik testler sahte subprocess ve sahte doğrulama kullanır; gerçek sudo veya sistem temizliği çalıştırmaz. Root ortamında da normal kullanıcı akışını sınamak için test fixture'ı etkin UID'yi 1000 olarak taklit eder; root reddi testi UID 0'ı açıkça taklit eder. Temiz checkout CI sonucu: Python 3.11 üzerinde **259 toplam (259 geçti, 0 atlandı)**. Gerçek Fedora kabul testi ayrıca açık kalır.


### Aşama 6 güvenlik notu

- Yedek parola aktarımı varsayılan olarak kapalıdır. Normal yol, önceden doğrulanmış sudo timestamp'iyle `sudo -n` kullanır. Her komuta parola aktaran yedek yol, parolanın tekrar tekrar stdin'e verilmesini ve komut başına ayrı hata/etkileşim yüzeyi oluşmasını gerektirdiğinden ilk sürümde kapalı tutulur.
