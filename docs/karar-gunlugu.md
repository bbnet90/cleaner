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
| 3 | Güvenli eylemler: `trashmgr`, `actions`, `runlog`, kilit | Tamamlandı (188 test geçti) |
| 4 | Durum makinesi ve iş kuyruğu | Bekliyor (durum geçiş tablosu eksik) |
| 5 | Arayüz | Bekliyor |
| 6 | Sudo kuralları | Bekliyor |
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
- `tests/test_actions.py` ve `tests/test_lock.py` eklendi. GitHub Actions / Python 3.11 doğrulaması: **188 test geçti**.
- Gerçek Fedora makinesinde temizlik denemesi yapılmadı. Kullanıcı makinesi doğrulaması, sahte klasör kontrolü ve rapor incelemesi sonraki kabul adımı olarak açık kalır.

### Aşama 4 ön koşulu

- Devir notunda durum makinesi için karar günlüğündeki bir geçiş tablosuna atıf yapılıyor; ancak mevcut `main` sürümünde ve karar günlüğünün önceki sürümünde bu tablo bulunmuyor. Durumlar ve izinli geçişler tahmin edilerek kodlanmayacak. Aşama 4 başlamadan önce geçiş tablosu karar günlüğüne eklenmeli.
