# Befrom — orta vadeli fırsat tarayıcısı

Kişisel kullanım için 1–4 haftalık tarama aracı. Faz 1 fiyatları çeker, kurallarla puanlar, bütçeyi dağıtır, süresi dolan sinyalleri ölçer ve sonucu Telegram’a yollar. Bu bir yatırım tavsiyesi değildir.

Portföy, butonlar ve elle işlem Telegram üzerinden çalışır. Gölge portföy ve ağırlıkların `rule_weights` tablosundan otomatik güncellenmesi sonraki fazlardadır. Puan ağırlıkları kodda değil tablodadır; uygulama yalnızca eksik satırı ekler, dolu satırın üzerine yazmaz.

## Kurulum

Python 3.12 ve bir Neon PostgreSQL veritabanı gerekir. SQLite kullanılmaz.

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

`.env` içine şunları yazın:

| Değişken | Anlamı |
|---|---|
| `DATABASE_URL` | Neon bağlantı dizesi. `sslmode=require` kalsın. |
| `TELEGRAM_TOKEN` | BotFather token’ı |
| `TELEGRAM_CHAT_ID` | Mesajın gideceği sohbet |
| `BUDGET_TRY` | Bir taramada dağıtılacak TL tutarı |
| `HC_PING_BIST` | BIST healthchecks ping adresi. Boşsa atlanır. |
| `HC_PING_CRYPTO` | Kripto healthchecks ping adresi. Boşsa atlanır. |
| `HC_PING_EVALUATE` | Ölçüm healthchecks ping adresi. Boşsa atlanır. |

Şemayı uygulayın:

```bash
alembic upgrade head
```

Varlık listesi ve varsayılan ağırlıklar ilk çalışmada `data/assets.csv` dosyasından yazılır. Ayrı bir seed komutu yoktur.

## Çalıştırma

Komutlar depo kökünden verilir.

```bash
python -m src.main --mode bist
python -m src.main --mode crypto
python -m src.main --mode evaluate
python -m src.main --mode all
```

- `bist`: BIST 100, BIST 30 bayrağı ve gram gümüş. Kıyas serileri (`XU100.IS`, `USDTRY=X`, `SI=F`) de saklanır.
- `crypto`: BTC, ETH, SOL, AVAX, XRP, BNB, ADA, LINK, DOT, DOGE için TRY paritesi. Sıra: Binance data-api, BtcTurk, CoinGecko. Kullanılan kaynak `price_history.source` alanına yazılır.
- `evaluate`: vadesi gelen sinyallerin getirisini yazar. Hisse ve gümüşte 5, 10, 20 işlem günü; kriptoda 7, 14, 30 takvim günü.
- `all`: üçünü sırayla çalıştırır. BIST ve kripto bütçeyi birbirine karıştırmaz; her tarama `BUDGET_TRY` tutarını kendi sinyallerine dağıtır.

Bir varlık hata verirse çalışma sürer. Ağ çağrıları 3 kez, araları artarak tekrarlanır. Her çalışma `run_logs` tablosuna yazılır. Saatler uygulamada `Europe/Istanbul`, veritabanı zaman damgaları UTC’dir. Mumun `date` alanı İstanbul takvim günüdür.

Testler:

```bash
pytest
```

## Evren

`data/assets.csv` Ekim–Aralık 2026 BIST 100 listesidir. BIST 30 olanlar `endeks_bist30=1` ile işaretlidir. Endeks 1 Ocak 2027’de yenilenecek; o zaman bu dosyayı güncellemek yeterlidir. Kodlar sade yazılır (`THYAO`). Uygulama hisseye `.IS`, kriptoya `/TRY` ekler.

Gram gümüş, aynı günün kapanışlarıyla `SI=F × USDTRY=X / 31.1035` formülünden hesaplanır.

250 mumdan kısa geçmişi olan varlık puanlanmaz ve günlüğe yazılır.

## Puan ve bütçe

Eşik 5 puandır. Sinyal tarihinden itibaren 10 takvim günü boyunca, onuncu gün dahil, aynı varlık için yeni sinyal yazılmaz. Kurallar:

| Kural | Varsayılan |
|---|---|
| Fiyat SMA200 üstünde | 2 |
| Yükselen trendde fiyat SMA50’nin %3 yakınında | 2 |
| RSI 30’un altında | 2 |
| RSI 30–45 ve son 3 günde yükseliyor | 1 |
| Son 3 günde MACD yukarı kesmiş | 1 |
| Hacim 20 günlük ortalamanın 1,5 katı ve gün pozitif | 1 |
| 52 haftalık dibe %10 yakın ve trend yukarı değil | -1 |

Bütçe en yüksek puanlı en fazla 5 sinyale, puana orantılı dağıtılır. Tek varlık tavanı %25’tir; bu yüzden az sayıda sinyal bütçenin tamamını kullanmaz. Hisse adedi tam lotdur, artan para mesajda kalan olarak görünür. Kripto ve gümüş ondalıklıdır. Stop seviyesi `fiyat - 2 × ATR` olarak saklanır.

Başarı: ufuk getirisi sıfırdan büyük ve kıyas getirisinden yüksek. Kıyas hissede XU100, kriptoda BTC/TRY, gümüşte USDTRY’dir. BTC kendi getirisiyle berabere kaldığında başarılı sayılmaz.

## GitHub Actions

`.github/workflows/scan.yml` üç zamanı tek akışta ayırır. Elle çalıştırmak için Actions sekmesinde **Tarama** → **Run workflow** ve mod seçilir.

| İş | Türkiye | UTC |
|---|---|---|
| BIST + gümüş, hafta içi | 18:30 | 15:30 |
| Kripto | 09:00 ve 21:00 | 06:00 ve 18:00 |
| Sonuç ölçme | 19:00 | 16:00 |

Depo sırlarına `DATABASE_URL`, `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID`, `BUDGET_TRY`, `HC_PING_BIST`, `HC_PING_CRYPTO` ve `HC_PING_EVALUATE` ekleyin. Migration, tarama adımından önce uygulanır. Her push ve pull request `ci.yml` içinde ruff, pytest, Worker testleri ve tip kontrolü çalıştırır. Zamanlanmış taramada testler geçmezse tarama başlamaz; Telegram’a `⛔ Testler başarısız, tarama yapılmadı` gider ve ilgili healthchecks adresi `/fail` alır.

[healthchecks.io](https://healthchecks.io) üzerinde üç check açın. BIST periyodu 1 gün, kripto 12 saat, ölçüm 1 gün. Grace olarak 30 dakika yeter. Her check’in ping adresini ilgili `HC_PING_*` değişkenine yapıştırın. Yerelde boş bırakılırsa ping atlanır. Çalışma başında `/start`, hatasız bitince çıplak adres, hata veya kısmi sonuçta `/fail` çağrılır. Ping hatası taramayı durdurmaz.

Kripto taraması kapanmamış günlük mumu kullanmaz. 09:00 çalışması gece 03:00’te kapanan mumu, 21:00 çalışması aynı mumu görür; ikinci çalıştırma sabahki ağ hatasını telafi eder.

## Cloudflare Worker

Butonlar ve menü `worker/` içindeki Cloudflare Worker’da çalışır. Tarama, ölçüm ve şema GitHub Actions ile Python’da kalır. Worker tablo oluşturmaz; Neon’a yalnızca SQL yazar.

`.github/workflows/deploy_worker.yml`, `worker/**` değişince ve Actions’tan elle çalışınca yayınlar. Ardından Worker adresine `setWebhook` çağırır ve `getWebhookInfo` çıktısını günlüğe yazar. Webhook kurulunca bot uzun yoklama kullanmaz.

Ek depo sırları:

| Sır | Anlamı |
|---|---|
| `CLOUDFLARE_API_TOKEN` | Workers Scripts düzenleme yetkisi olan API token |
| `CLOUDFLARE_ACCOUNT_ID` | Cloudflare hesap kimliği |
| `TELEGRAM_WEBHOOK_SECRET` | Webhook başlığını doğrular. BotFather token’ı değildir. 1–256 karakter; yalnızca harf, rakam, `_` ve `-`. |

Token için Cloudflare’de **My Profile → API Tokens → Edit Cloudflare Workers** şablonunu kullanın. Hesap kimliği Workers sayfasının sağındadır. İlk yayından önce aynı hesapta bir `workers.dev` alt alanı açın; açılmazsa yayın durur ve webhook kurulmaz. `DATABASE_URL`, `TELEGRAM_TOKEN` ve `TELEGRAM_CHAT_ID` mevcut sırlardır; yayın bunları Worker secret olarak da yükler. Webhook sırrı `.env` dosyasına yazılmaz.

## Bot

Yalnızca `TELEGRAM_CHAT_ID` sohbeti işlenir. `/start` alt menüyü açar:

- **Portföyüm:** pozisyon, toplam değer, kâr/zarar ve nakit. Nakit hareketi yoksa alışlar uyarısız yazılır. Sat butonu eldeki miktardan fazlasını kaydetmez.
- **Kaçırdıklarım:** almadığın ve süresi dolan sinyaller. Detayda giriş, bugünkü fiyat, en yüksek, en düşük ve stop durumu vardır.
- **Karne:** sinyal, aldın, almadın ve cevapsız sayıları. Haftalık rapor sonraki fazdadır.
- **İşlem ekle:** alış, satış, nakit ekle, nakit çek. Tanınmayan sembolde yakın adlar sorulur. `/iptal` açık adımı kapatır.

Sinyal mesajındaki butonlar Aldım, Farklı aldım ve Almadım’dır. Aldım önerilen adet ve fiyatla yazar. Nakit tanımlıysa ve yetmiyorsa bot sormadan kaydetmez. Farklı aldım adet ve fiyat ister; hisse adedi tam sayı olmalıdır. Karar 24 saat içinde geri alınabilir. Aynı pozisyonda daha yeni bir satış varsa geri alma reddedilir. Cevap yoksa bir kez hatırlatılır; hisse ve gümüşte üç işlem günü, kriptoda üç takvim günü sonra süre dolar. Süresi dolan mesajda yedi gün boyunca **Aslında karar verdim** kalır.
