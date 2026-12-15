# AGENTS.md — Süpürge geliştirme kılavuzu

Bu dosya, bu depoda çalışan insanlar ve kodlama modelleri (OpenCode, Copilot, Codex vb.) içindir. Önce bunu, sonra `docs/karar-gunlugu.md` dosyasını oku. Çelişki olursa **karar günlüğü kazanır**.

## Proje nedir

Fedora için güvenli, kural tabanlı disk temizleme aracı. Python 3.11+, Textual arayüzü, bağımlılıklar yalnızca `textual` ve `psutil`. Paket ve komut adı `supurge`, depo adı `cleaner`.

Araç kendi kafasına göre karar vermez: neyin taranacağı, riski ve nasıl temizleneceği `src/supurge/data/default_rules.toml` içindeki kurallarda yazar. Akış her zaman: **tara, raporla, onayla, temizle**.

Güncel aşama durumu bu dosyada tutulmaz, `docs/karar-gunlugu.md` içindeki aşama tablosuna bak. Aşama 6 (sudo, `core/privilege.py`) ayrı bir PR'da olabilir; `main`'de henüz yoksa ona dayanan şeyler yazma.

## Katmanlar (kesin kural)

```text
ui  ->  app  ->  core
```

- `src/supurge/core/`: arayüzden bağımsız mantık (models, rules, safety, age, scanner, openfiles, report, paths, lock, trashmgr, runlog, actions).
- `src/supurge/app/`: durum makinesi (`state.py`), orkestratör (`orchestrator.py`), komut satırı (`cli.py`).
- `src/supurge/ui/`: Textual arayüzü (`app.py`).
- `src/supurge/data/`: varsayılan kurallar.

`ui` yalnızca `app`'i, `app` yalnızca `core`'u çağırır. **`core` hiçbir zaman `app` ya da `ui` içe aktarmaz.** Bir arayüz hatasını düzeltirken `core`'a dokunma.

## Çalıştırma ve test

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
python -m pytest -q
supurge report              # hiçbir şey silmez
supurge ui                  # etkileşimli arayüz
```

Termux/Android'de `psutil` derlenmez; sistem paketinden kur ve `PYTHONPATH=src` ile çalıştır. Gerçek doğrulama Fedora'da yapılır.

## Güvenlik kuralları (hiçbir değişiklikte gevşetilmez)

1. Raporlamadan silme yok (dry-run varsayılan).
2. Kural yolları yalnızca ev klasörü, `/tmp`, `/var/tmp`, `/var/cache` altında olabilir. `/`, `~`, ev klasörünün kendisi gibi çıplak ya da geniş yollar reddedilir.
3. Korumalı klasörler (`.ssh`, `.gnupg`, `.mozilla` vb.) ve kullanıcının `never_touch` listesi asla silinmez.
4. Sembolik bağlantılar takip edilmez. Her eylemden hemen önce yol `SafetyContext.check_action_path` ile yeniden doğrulanır.
5. Kullanıcı dosyaları çöp kutusuna taşınır, kalıcı silinmez. Çöp kutusu temizliği yalnızca çalışma başındaki snapshot listesine dokunur.
6. Farklı disk ya da izin hatasında kopyalayıp silme yapma; öğeyi atla ve raporla.
7. Tek kopya kilidi vardır. Günlük yazılamıyorsa hiçbir şey silinmez.
8. Komutlar kabuksuz, argüman listesiyle çalışır (`shell=True` yasak). İzinli komutlar yalnızca `dnf`, `flatpak`, `journalctl`.
9. Sudo parolası: yalnızca silme başlamadan hemen önce, yalnızca sudo kuralı seçiliyse, maskeli kutudan istenir. `bytearray` olarak tutulur, kullanımdan sonra sıfırlanır; günlüğe, hata metnine, ekrana, ortam değişkenine ya da komut satırına asla yazılmaz.
10. Uygulama root olarak başlamayı reddeder.
11. Riskli kurallar (`risk = "risky"`) varsayılan olarak kapalıdır. Crash raporları ve Ollama modelleri yalnızca raporlanır, silinmez.

## Geliştirme kuralları

- **Her iş ayrı dalda ve PR ile.** `main`'e doğrudan commit atma. Kullanıcı (Enes) "çalışıyor" demeden merge etme.
- **Aşama aşama ilerle.** Bir aşamanın kabul ölçütleri bitmeden sonrakine geçme. Kodlama sırasında yeni özellik ekleme; fikirleri karar günlüğüne "sonraya" olarak yaz.
- **Karar günlüğündeki bir kararı değiştirmek için önce gerekçesiyle günlüğe yaz.** Durum makinesinin geçiş tablosu `app/state.py` ile birebir uyumlu kalmalı; tabloda olmayan geçiş reddedilir.
- **Kapsam dışı:** otomatik zamanlama, başka dağıtım desteği, ayrı disklerdeki çöp kutuları, ağ/bulut, masaüstü arayüzü, çoklu çekirdek, crash raporu ve Ollama modeli silme.
- Hata bildirildiğinde önce hangi katmanda (ui, app, core, kural dosyası) olduğunu belirle, sonra düzelt.
- Gerçek `sudo`, `dnf`, `flatpak` testlerde çalıştırılmaz. Sahte komut çalıştırıcı ve sahte doğrulama kullan.

## Test yazma notları

- Test sonucunu **temiz klonla** ve normal kullanıcıyla çalıştır, "X toplam (Y geçti, Z atlandı)" biçiminde yaz. Root ile çalıştırınca izin testi atlanır; bu sayı farkını hata sanma.
- Sahte ev klasörü `/tmp` altında olamaz: `/tmp` kuralı korumalı klasörleri kapsadığı için reddedilir. Gerçek ev altında geçici klasör kullan (bkz. `tests/conftest.py` ve `tests/test_cli.py`).
- Güvenlik testleri ilk yazılır: çıplak yol, izinli kök dışı, sembolik bağlantı kaçışı, `..`, korumalı klasör.
- Yeni davranış için en az bir test ekle. Arayüz davranışı yalnızca Textual'da elle doğrulanabilir; PR açıklamasında bunu açıkça "manuel kontrol edildi / edilmedi" diye yaz.

## PR açıklaması şablonu

1. Ne değişti (kısa madde madde).
2. Hangi katman etkilendi.
3. Test sonucu (temiz klon, normal kullanıcı).
4. Manuel kontrol durumu.
5. Güvenlik katmanları etkilendi mi? Etkilendiyse nasıl korunduğu.

## Dosya haritası (özet)

| Dosya | Sorumluluk |
| --- | --- |
| `core/safety.py` | Yol doğrulama, izinli kökler, korumalı klasörler |
| `core/rules.py` | Kural yükleme ve doğrulama |
| `core/scanner.py` | Salt okunur tarama |
| `core/actions.py` | Plan oluşturma ve yürütme, geri alma |
| `core/trashmgr.py` | Çöp kutusu (FreeDesktop kuralı) |
| `core/runlog.py` | Çalışma günlüğü, geri alma kaydı |
| `core/lock.py` | Tek kopya kilidi |
| `app/state.py` | Durum makinesi |
| `app/orchestrator.py` | Tarama, onay, kuyruk, kilit yönetimi |
| `ui/app.py` | Textual arayüzü |
