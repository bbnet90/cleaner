# Süpürge

Fedora için güvenli, kural tabanlı disk temizleme aracı. Hedeflenen terminal arayüzü Textual'dır.

Araç kendi kafasına göre karar vermez. Neyin taranacağı, neyin riskli sayılacağı ve nasıl temizleneceği bir kural dosyasında yazar. Varsayılan akış her zaman şudur: **tara, raporla, onayla, temizle**.

## Durum

Geliştirme aşamasında. Aşama 1 (çekirdek), Aşama 2 (tarama ve rapor) ve Aşama 3 (güvenli eylem motoru, çöp kutusu, günlük ve kilit) tamamlandı; test paketi Python 3.11 üzerinde 188 testten geçti. `execute_plan` henüz CLI veya Textual arayüzüne bağlanmadı. Kullanılabilir komut şu an yalnızca **hiçbir şey silmeyen** `report` komutudur. Durum makinesi ve orkestratör Aşama 4 kapsamında geliştirildi ve inceleme PR'ındadır; Textual arayüzü henüz eklenmedi. Aşama planı için `docs/karar-gunlugu.md` dosyasına bak.

## Rapor alma (hiçbir şey silinmez)

```bash
supurge report                          # varsayılan seçimle rapor
supurge report --all --max-items 20     # kapalı kuralları da seçili göster, daha çok öğe listele
supurge report --age tmp=1m --age app-cache-misc=1w   # yaş seçimini değiştir (1w, 1m, 3m)
```

Kurulum yapmadan denemek için proje klasöründe `python -m supurge report` da çalışır (önce `pip install -e ".[dev]"`).

Raporda her kural için yöntem (siler, çöp kutusuna taşır, komut çalıştırır, yalnızca raporlar), yaş seçimi, öğe sayısı, boyut, en büyük öğeler, uyarılar ve açık uygulama bilgisi görünür. Sudo isteyen kurallarda dosya listesi çıkmaz, tahmini boyut ve çalışacak komut gösterilir.

## Neler yapacak

- **Temizlik:** önbellek, geçici dosya, log ve paket artıkları. Yaş filtresi (1 hafta, 1 ay, 3 ay) olan kurallarda seçilebilir.
- **Büyük ve unutulmuş dosyalar:** ev klasöründeki büyük dosyaları bulur, seçilenleri çöp kutusuna taşır (kalıcı silme yok).
- **Artık klasörler:** silinmiş uygulamalardan kalan klasörleri tahmin eder, tahmin olarak işaretler.
- **Sistem temizliği:** `dnf`, `journalctl` gibi komutlar için sudo şifresi, silme başlamadan hemen önce maskeli bir kutudan istenir.

## Güvenlik ilkeleri

1. Raporlamadan silme yok (dry-run varsayılan).
2. Kural yolları yalnızca ev klasörü, `/tmp`, `/var/tmp` ve `/var/cache` altında olabilir. `/`, `~` gibi çıplak yollar reddedilir.
3. Sembolik bağlantılar takip edilmez.
4. Her eylemden önce yol yeniden doğrulanır.
5. Kullanıcı dosyaları çöp kutusuna taşınır, kalıcı silinmez.
6. Riskli kurallar varsayılan olarak kapalıdır.
7. Sudo ile yalnızca kural listesinde tanımlı komutlar (`dnf`, `flatpak`, `journalctl`) çalışır.

## Geliştirme

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

Python 3.11 ve üzeri gerekir.

## Proje yapısı

```text
src/supurge/
  core/    çekirdek mantık (arayüzden bağımsız)
  app/     iş kuyruğu, durum makinesi, komut satırı
  ui/      Textual arayüzü
  data/    varsayılan kurallar (default_rules.toml)
tests/     birim testleri
docs/      karar günlüğü
```

Katman kuralı: `ui` yalnızca `app`'i, `app` yalnızca `core`'u çağırır. `core` hiçbir zaman `ui` ya da `app`'ten bir şey içe aktarmaz.

## Kendi kuralını yazma

`~/.config/supurge/user_rules.toml` dosyasında yeni kurallar tanımlanabilir, `never_touch` ile dokunulmayacak yollar yazılabilir, `disable` ile varsayılan kurallar gizlenebilir. Varsayılan kural kimlikleri yeniden tanımlanamaz. Geçersiz bir kullanıcı kuralı yalnızca uyarı üretir, diğer kurallar yüklenmeye devam eder.

## Lisans

MIT
