# Plan: "Şu an ne alabilirim?" + /firsat <tutar> + "Geç aldım"

## Context
Kullanıcının eline para geçtiğinde, eski sinyallerden (Aldım denmemiş, resmi sonucu
çıkmamış) hangilerinin hâlâ alınabilir olduğunu görmek istiyor. Şu an yalnız
"Kaçırdıklarım" var; o "alsaydın ne olurdu" der, "şimdi alınır mı" demez. Geç alınan
pozisyon da kaydedilemiyor (Aldım/Farklı aldım asıl kararı değiştirir, karneye
girer). Hedef: hesap tek yerde (Python, Actions), Worker yalnız tetikler; asıl
sinyalin girişi, resmi sonucu, karnesi ve rastgele kıyası değişmez; geç girişler
ve "ALINABİLİR" denenler ayrı tablolarda, ayrı ölçülür.

Dal: `test/gec-giris`, `test/savepoint` üzerinden. Hiçbir yayın main'e F3-f gerçek
koşusu bitip savepoint main'e alınmadan girmez (kod dondurma: lock.py
FREEZE_ALLOWED yalnız frozen.json).

## Onaydan sonra yapılacak tek iş: G0
1. `git switch test/savepoint` → `git switch -c test/gec-giris`.
2. Bu planın tam metni `docs/GEC_GIRIS_PLAN.md`'ye yazılır.
3. ROADMAP.md güncellenir (aşağıdaki "ROADMAP.md güncellemesi").
4. Commit (ROADMAP'te G0 ✅ tarih + hash), `git push -u origin test/gec-giris`.
5. `git switch main`. DUR. G1'e başlanmaz.

## Yayınlar ve dilimler
- **Yayın 1 = G1–G4**: sorgu ve sonuç mesajı; "Geç aldım" düğmesi YOK.
  - G1: migration 0013 (opportunity_queries, opportunity_items) + models +
    repository + backup listesi + Worker EXPECTED_REVISION; PG testleri.
  - G2: `src/opportunity/rules.py` saf kurallar + adet + geçerlilik takvimi; testler.
  - G3: `src/opportunity/job.py`, `message.py`, `.github/workflows/firsat.yml`;
    sahte fetch ile testler.
  - G4: Worker menü düğmesi, `/firsat`, tutar sorusu, claim, günlük sınır,
    "Bakıyorum", dispatch, eşzamanlılık; vitest + SQL kataloğu.
- **Yayın 2 = G5**: migration 0014 (late_entries); "Geç aldım" akışı, geri alma,
  çakışma reddi, Kaçırdıklarım notu.
- **Yayın 3 = G6**: migration 0015 (late_results, opportunity_paper); geç girişin
  ve ALINABİLİR gölgesinin ayrı ölçümü.
- G7: her yayın main'e alındıktan sonra uçtan uca Telegram testi.
  workflow_dispatch yalnız varsayılan daldaki workflow için çalışır; canlı deneme
  ancak main'de yapılır, dalda yalnız testler.
- Her dilim commit'i ROADMAP'e ✅ tarih + hash, bulgular ve sırayı yazar.
- Her migration yalnız ekleme yapar (yeni tablo/index), downgrade tabloyu siler;
  eski kod yeni tabloları görmez, geriye uyumlu.

## Mevcut akış ve çakışmalar (kod okundu)
- `signal_decisions.status`: pending → bought / bought_different (Aldım, Farklı
  aldım), skipped (Almadım), 3 seans/gün sonra expired (reminders.py). Expired'da
  7 gün `d:x:l` "Aslında karar verdim"; kararda 24 saat `d:x:u` geri alma.
- Karne (`v_signal_report`) ve haftalık karne yalnız `signal_decisions` +
  `signal_results` (+ gerçekleşen K/Z için `v_realized_pnl`) okur.
- `transactions.signal_id` yalnız stop uyarısı adaylarında
  (repository.stop_candidates) okunur → geç alım signal_id'li yazılınca gerçek
  pozisyon stop uyarısı sinyalin ilk stop'uyla (× scale_factor) çalışır. İstenen
  davranış.
- Çakışmalar:
  1. **Yanıtsız (pending)**: listelenir, durumu hesaplanır, Geç aldım düğmesi
     verilmez; satırda "Kararın açık: asıl mesajdaki Aldım/Farklı aldım ile
     kaydet". ALINABİLİR ise adet hesabına girer.
  2. **Expired + 7 gün "Aslında karar verdim"** ve **skipped + 24 saat "Kararı
     değiştir"** (G5): iptal edilmemiş geç giriş varsa `d:x:b/f/y/l/u` reddedilir:
     "Bu sinyale geç giriş kaydın var; önce onu geri al." Tersi: geç aldım
     onayında decision yeniden okunur; bought olduysa reddedilir.
  3. **Kaçırdıklarım** (G5): sinyal listede kalır, satıra "· geç aldın dd.mm".
  4. **Portföyüm / nakit**: geç alım gerçek alış satırıdır; nakit yetmezse mevcut
     "Nakit yetmiyor / Yine de kaydet" deseni.
  5. **Gerçekleşen K/Z** (`v_realized_pnl`): geç alım satılırsa orada görünür
     (gerçek işlem); sinyal sayımına girmez.
  6. **Geri alma** (G5): "↩️ Geç alımı geri al" 24 saat; sonra satış varsa engel
     (undoDecision `blocked` deseni).
  7. **Komisyon**: Worker gerçek işlemde fee=0 yazıyor; geç alım da etkilenir. Bu
     planda çözülmez; ROADMAP'teki mevcut madde (Faz 3 bölümü, "Gerçek işlem
     komisyonu bu turun kapsamı dışında") altına not düşülür.

## Durum kuralları (Python, saf: `src/opportunity/rules.py`)
Kapsam: decision ∈ (skipped, expired, pending), `signal_results`'ta is_final=true
yok, iptal edilmemiş geç giriş yok (G5'ten sonra).

1. **Fiyat**: yalnız kapsamdaki varlıklar `collect_prices` ile taze çekilir,
   bellekte kullanılır; price_history'ye, signals.scale_anchor'a, kalite
   tablosuna YAZILMAZ (`signal_candles` yazdığı için kullanılmaz; `anchor_for`,
   `scale_of`, `to_signal_scale` doğrudan çağrılır). `closed_candles(now=...)`,
   tazelik `inspect_candles` stale_date ile.
2. **VERİ YOK** (asla ALINABİLİR değil):
   - fetch düştü ya da son kapanmış mum beklenen gün değil;
   - hisse/gümüşte seans günü, saat 18:10–18:30 arası ve günün mumu henüz yok →
     neden "Seans kapandı, günün mumu henüz gelmedi; 18:30'dan sonra tekrar dene";
     18:30 sonrası hâlâ yoksa "günün mumu alınamadı (son dd.mm)";
   - aktif kalite dışlaması (`is_signal_blocked`) → "fiyat sıçraması, N seans
     beklemede" (N = `exclusion_until`'e kalan seans);
   - ölçek tutarsız (`consistent=False`) → "fiyat geçmişi tutarsız düzeltildi";
   - giriş mumu oluşmuş olması gerekirken bulunamıyor (aşağıda 3);
   - ATR elde edilemiyor.
3. **İlk giriş = gölge girişi**: sinyalden sonraki ilk mumun açılışı. Önce
   `paper_positions` (book='shadow') entry_price/entry_date; yoksa taze mumlardan
   aynı tanımla. Giriş mumu henüz oluşmadıysa (sinyal günü son kapanmış mum)
   signals.price ve sinyal günü, mesajda "giriş: sinyal fiyatı, gölge henüz
   girmedi". Oluşmuş olması gerekirken (son kapanmış mum sinyal gününden sonra)
   bulunamıyorsa VERİ YOK.
4. **ATR (sinyal anı)**: `signals.indicators_snapshot["atr"]` (öneri ölçeği,
   atr_source='snapshot'). CoinGecko kaynaklı sinyalde (stop = fiyat × 0,92 ile
   yazılmış) ATR yerine `(signals.price − ilk stop) / 2`, atr_source=
   'stop_derived'. Kaynak tespiti: kayıtlı stop = price × 0,92 (8 ondalığa
   yuvarlamayla birebir) ve snapshot ATR'si 2-ATR stopuyla uyuşmuyor; uyuşmazlıkta
   test kanıtı ile karar G2'de. Snapshot'ta ATR yoksa/0 ise de stop_derived.
5. **Ölçek**: hesaplar öneri ölçeğinde; MESAJDAKİ BÜTÜN FİYATLAR (ilk giriş, alt
   ve üst sınır, stop, güncel) gerçek ölçekte = öneri ölçeği × factor (güncel fiyat
   zaten gerçek). Temettü/bölünme düşüşü sahte stop üretmez.
6. **Gün sayımı**: giriş günü 0; geçen süre, sorgudan sonraki **ilk geçerli alım
   günü**ne kadar sayılır (son muma göre değil). Hisse/gümüş `sessions_since`
   (işlem takvimi), kripto takvim günü.
7. **BOZULDU** (herhangi biri): giriş gününden itibaren mumlarda min low ≤ stop;
   `güncel − stop < 0,5 × ATR`; `güncel ≤ SMA200` (trend_up, scoring.py ile aynı
   tanım; yalnız `src/analysis/indicators` çağrılır).
8. **KAÇTI** (herhangi biri): `güncel > ilk giriş + 1 × ATR`; geçen süre > 10 seans
   (hisse/gümüş) / > 15 takvim günü (kripto).
9. Öncelik VERİ YOK > BOZULDU > KAÇTI > ALINABİLİR; `reasons` hepsini tutar.
10. Sınırlar: eşitlik geçer (güncel = giriş + 1 ATR alınabilir; güncel − stop =
    0,5 ATR alınabilir; tam 10. seans / 15. gün alınabilir, 11. / 16. kaçtı).
    Decimal.
11. **Geçerli fiyat aralığı** (ALINABİLİR satırında, gerçek ölçek): alt = stop +
    0,5 ATR, üst = ilk giriş + 1 ATR; metin "Alırken fiyat bu aralığın dışındaysa
    alma".
12. **Geç alım için kalan**: 10 − geçen seans (kripto 15 − geçen gün).

## Geçerli alım günleri (Python hesaplar, sorguda saklanır; Worker yalnız okur)
- Hisse/gümüş (işlem takvimi `src/validation/calendar`): sorgu seans açılmadan
  önceyse yalnız o gün; seans içindeyse o gün + sonraki ilk işlem günü; seans
  sonrası, hafta sonu ya da tatildeyse yalnız sonraki ilk işlem günü. Kapanış
  SESSION_CLOSE 18:10; açılış saati kodda yok → `src/opportunity` içinde 10:00
  sabiti (config.py'ye eklenmez).
- Kripto: [sorgu TR günü, (sorgu anı + 24 saat) TR günü].
- "İlk geçerli alım günü" = aralığın ilk günü (gün sayımı buna göre).
- G5'te geç alım tarihi bu aralıkta olmalı; düğmeye basma anı değil girilen tarih
  belirler, kayıt sonradan da kabul edilir. Gelecek tarih red. Aralık dışı: "Bu
  tarih bu sorgunun aralığında değil (dd.mm–dd.mm). Yeniden sorgula."

## Adet
- Girilen tutar = "şu an yatırabileceğin toplam nakit"; kayıtlı nakit (v_cash)
  hesaba katılmaz.
- Tavan: varlık başına oda = %25 × (açık pozisyonların güncel değeri
  [v_positions.market_value] + girilen tutar) − o varlıkta tutulan değer; ≤0 ise
  adet 0, "tavan dolu".
- Paylaştırma: yalnız ALINABİLİR, `signals.total_score`'a göre en fazla 5
  (eşitlik budget.allocate sırası), `allocation_ratios(..., max_ratio=Decimal(1))`;
  pay odaya kırpılır; `adet = floor(pay / (fiyat × (1 + fee)))`, fee
  `measure.fee_rate_for`; hisse tam sayı, kripto/gümüş budget.allocate yuvarlaması.
- Tavan ve yuvarlama artığı dağıtılmaz: "Nakit kalan: X TL (tavan Y, yuvarlama Z)".
- Pozisyon değeri eksikse (son fiyat yok) adet hesaplanmaz: "pozisyon değeri
  eksik, adet yok".
- budget.py değişmez; yalnız `allocation_ratios` çağrılır.

## Veri modeli
- 0013 `opportunity_queries`: id, update_id (unique), requested_at, amount_try,
  status ('dispatched','running','done','failed'), dispatched_at, github_status,
  reached_actions bool, started_at, finished_at, error, sent_at, rules_version,
  portfolio_value_try, leftover_try, first_valid_stock, valid_to_stock,
  first_valid_crypto, valid_to_crypto. Tek aktif sorgu: kısmi unique index
  `WHERE status IN ('dispatched','running')`.
- 0013 `opportunity_items`: (query_id, signal_id) PK, status ('alinabilir',
  'kacti','bozuldu','veri_yok'), reasons jsonb, decision_status, entry_price,
  entry_date, entry_source, atr, atr_source, stop, scale_factor, close_date,
  close_real, band_low_real, band_high_real, stop_distance_pct, elapsed,
  remaining, trend_up, min_low, fee_rate, quantity, amount_try, cap_room_try.
- 0014 `late_entries`: id, signal_id, query_id, transaction_id (unique FK),
  entry_date, entry_price, quantity, update_id (unique), created_at,
  is_cancelled, cancelled_at. transactions: 'buy', source 'button', signal_id =
  sinyal, note 'geç giriş'; CHECK kısıtları değişmez.
- 0015 `late_results` (gerçek geç alım ölçümü) ve `opportunity_paper`
  (ALINABİLİR gölgesi): ayrı tablolar, signal_results'a ve paper_positions'a
  yazılmaz.
- `src/jobs/backup.py` tablo listesi her migration'da güncellenir.

## Akış (Yayın 1)
1. Alt menüye 3. satır "💰 Şu an ne alabilirim?" ya da `/firsat 5000`. Buton ya
   da tutarsız `/firsat` → "Şu an yatırabileceğin toplam nakit ne kadar? Örnek:
   5000" (chat_state `opp_amount`, 10 dk), `parseAmount`.
2. Worker (`worker/src/opportunity.ts`): chat kontrolü (mevcut); tek SQL'de
   processed_updates claim + günlük sınır + aktif sorgu yoksa INSERT.
   - Günlük sınır 10 (TR günü): Actions'a ulaşan (dispatch 2xx,
     reached_actions=true) her sorgu sayılır, sonradan failed olsa da; ulaşmayan
     sayılmaz. Aşılırsa "Bugünkü sorgu hakkı doldu (10/10)".
   - Aktif sorgu varsa "Zaten bakıyorum (#12), sonuç birazdan gelir."
   - Önce "🔎 Bakıyorum…" gönderilir, sonra `firsat.yml` dispatch (inputs:
     query_id, ref main); 4xx/5xx → "Tetiklenemedi (GitHub 401: …)", failed,
     reached_actions=false.
   - 15 dk'dan eski aktif sorgu sonraki basışta 'failed' yapılır, yenisi açılır.
3. `firsat.yml`: concurrency `befrom-firsat`, cancel-in-progress false, timeout
   5 dk, `python -m src.opportunity.job --query-id N`; hata alert işi scan.yml
   deseni.
4. Python: schema guard → `UPDATE ... SET status='running' WHERE id=N AND
   status='dispatched'` (0 satırsa sessiz çık: re-run ya da failed sayılmış) →
   hesap → items + `status='done'` tek transaction'da, `WHERE status='running'`
   koşuluyla; 0 satır (bu arada failed sayılmış) → hiçbir şey yazılmaz, mesaj
   GÖNDERİLMEZ → yalnız güncelleme başarılıysa mesaj gönderilir, sent_at yazılır.
   Hata: `WHERE status='running'` ile failed + "Bakamadım (kod …)".

## Örnek mesajlar (sorgu: Cumartesi 26.12.2026 14:00)
```
🔎 Bakıyorum, sonuç birazdan ayrı mesajla gelir (10.000 TL için).
```
```
💰 Şu an ne alabilirim?
Şu an yatırabileceğin toplam nakit: 10.000 TL (komisyon dahil hesap)
Fiyatlar kapanmış mum: hisse/gümüş 25.12 Cuma kapanışı, kripto 25.12 kapanışı.
İlk geçerli alım günü: hisse/gümüş 28.12 Pazartesi · kripto 26.12 (27.12'ye kadar).

✅ #14 AHGAZ · ALINABİLİR (almadın)
İlk giriş 18,45 TL · şimdi 18,95 TL · stop 17,20 TL (stopa %9,2)
Geçerli aralık 17,50–19,05 TL. Alırken fiyat bu aralığın dışındaysa alma.
Geç alım için kalan: 2 işlem günü (28.12'de 8. seans) · Adet: 243 lot (4.614,06 TL)

✅ #17 EREGL · ALINABİLİR (cevapsız)
Kararın açık: asıl mesajdaki Aldım/Farklı aldım ile kaydet.
İlk giriş 41,10 TL · şimdi 41,60 TL · stop 39,00 TL (stopa %6,3)
Geçerli aralık 39,40–41,90 TL. Alırken fiyat bu aralığın dışındaysa alma.
Geç alım için kalan: 6 işlem günü · Adet: 119 lot (4.960,30 TL, tavana kırpıldı)

⏩ #11 BTC · KAÇTI: fiyat 3.240.000 TL > üst sınır 3.180.000 TL (giriş + 1 ATR)
🛑 #9 Gümüş · BOZULDU: 19.12'de stop görüldü (en düşük 41,20 ≤ stop 41,50)
❔ #16 THYAO · VERİ YOK: fiyat sıçraması, 3 seans beklemede

Nakit kalan: 425,64 TL (tavan 397,12 TL, yuvarlama 28,52 TL)
Tavan: varlık başına %25 × (pozisyonlar 9.950 TL + 10.000 TL) = 4.987,50 TL.
AHGAZ fiyat geçmişi ×0,979 düzeltildi (temettü); tüm fiyatlar bugünkü gerçek ölçekte.
Yatırım tavsiyesi değildir. Bu kuralların kazandırdığı henüz kanıtlanmadı, izleme amaçlıdır.
```
(Yayın 2'de ALINABİLİR + almadın/süresi doldu satırlarına [Geç aldım #14] düğmesi.)
```
Şu an alınabilir eski öneri yok.
(3 sinyal bakıldı: 2 kaçtı, 1 bozuldu · 25.12 kapanışı)
Bu kuralların kazandırdığı henüz kanıtlanmadı, izleme amaçlıdır.
```
```
❔ #16 THYAO · VERİ YOK: Seans kapandı, günün mumu henüz gelmedi; 18:30'dan sonra tekrar dene.
```
```
Zaten bakıyorum (#12), sonuç birazdan gelir.
```
```
✅ Geç giriş kaydedildi: 240 lot AHGAZ × 19,02 TL, 28.12.2026 (#14, asıl sinyal sonucu değişmez).
[↩️ Geç alımı geri al]
```
Hesap kontrolü: tavan 0,25 × 19.950 = 4.987,50; puan 6 ve 7 → 4.615,38 / 5.384,62;
AHGAZ 243 × 18,95 = 4.604,85 + %0,2 = 4.614,06; EREGL 4.987,50'ye kırpılır, 119 ×
41,60 = 4.950,40 + %0,2 = 4.960,30; tavan artığı 5.384,62 − 4.987,50 = 397,12;
yuvarlama (4.615,38 − 4.614,06) + (4.987,50 − 4.960,30) = 1,32 + 27,20 = 28,52;
nakit kalan 425,64. Bu örnek G2'de birebir test olur.
Seans sayımı: 16.12 giriş → 28.12 = 8 seans (17, 18, 21, 22, 23, 24, 25, 28).

## Hata durumları
GitHub token yok/401/403/422/5xx (sınıra sayılmaz) · Actions kuyrukta kalır (15
dk sonra failed; iş sonradan biterse durum değişmez, mesaj yok) · job düşer
(failed + mesaj + alert işi) · tek varlık fetch hatası (yalnız o VERİ YOK) · tüm
fetch düşer (hepsi VERİ YOK, mesaj yine gelir) · seans sonrası mum gelmedi
(18:30 metni) · kalite dışlaması · şema uyuşmazlığı (Worker "güncelleniyor",
Python mesajla çıkar) · tutar okunamaz/belirsiz · 1 lot alınmıyor · pozisyon
değeri eksik · mesaj > 4096 (`split_message`) · Telegram gönderimi düşer (sent_at
boş) · çift basma (claim + kısmi unique index) · günlük sınır · (G5) decision
bought olmuş, geç giriş zaten var, tarih aralık dışı, nakit yetmez.

## Değişecek / yeni dosyalar
- Yeni: `src/opportunity/{__init__,rules,job,message}.py`, `alembic/versions/
  0013_opportunity.py` (0014, 0015 sonraki yayınlarda), `.github/workflows/
  firsat.yml`, `worker/src/opportunity.ts`, `docs/GEC_GIRIS_PLAN.md` (G0), testler.
- Değişen: `src/db/models.py`, `src/db/repository.py`, `src/jobs/backup.py`,
  `worker/src/{menu,handle,flow,sql,dispatch,revision}.ts` (dispatch:
  `dispatchTarget` firsat hedefini de üretir), ROADMAP.md; G5'te Kaçırdıklarım
  satırı.
- Dokunulmaz: `src/analysis/*`, `src/config.py` eşik/puan, 10 gün tekrar kuralı,
  `src/backtest/*`, `src/portfolio/budget.py`, `src/evaluation/measure.py` (yalnız
  çağrılır), reminders.py kuralları, signal_results yazımı, random_book, shadow.

## Testler
- `tests/test_opportunity_rules.py`: her durum ve öncelik; sınırlar (tam giriş +
  1 ATR / +1 kuruş; tam stop + 0,5 ATR / −1 kuruş; low = stop; 10./11. seans;
  kripto 15./16. gün); gün sayımı ilk geçerli alım gününe göre; giriş mumu yok →
  signals.price, olmalıyken yok → VERİ YOK; ATR snapshot / stop_derived
  (CoinGecko); ölçek ×0,979 ve ×2 bölünmede sahte stop yok, mesajdaki tüm
  fiyatlar gerçek ölçekte ve aralık = stop + 0,5 ATR … giriş + 1 ATR; tutarsız
  ölçek → VERİ YOK; kalite dışlaması metni ve N; açık mum dışarıda (18:09/18:10,
  00:00 UTC); 18:10–18:30 metni, 18:30 sonrası metni; bayat mum → VERİ YOK.
- Geçerli alım günleri (Python ve Worker ortak tablo): seans öncesi / içi /
  18:10 sonrası; **Cumartesi 26.12.2026 → hisse 28.12, kripto 26.12–27.12**;
  cuma akşamı → pazartesi; 31.12.2026 akşamı → 01.01 tatil → 04.01.2027;
  kripto 23:59 sorgu; gelecek tarih red.
- Adet: komisyon, tam lot, tavan dolu, < 1 lot, kayıtlı nakit sonucu
  değiştirmez, 6 ALINABİLİR'de ilk 5, puan eşitliği, tek sinyal tamamını alır
  (max_ratio=1), tavan ve yuvarlama artığı, pozisyon değeri eksik.
- `tests/test_opportunity_job.py` (sahte fetch, ağ yok): kapsam (bought, final,
  geç girişli hariç); price_history / scale_anchor / kalite tablosu yazılmaz;
  'dispatched' değilse sessiz çıkış; failed sayılmış sorgu iş bitince 'failed'
  kalır ve mesaj gönderilmez; hata akışı.
- `tests/test_opportunity_message.py`: ALINABİLİR ayrıntılı, diğerleri tek satır,
  boş liste metni, kapanış cümlesi, split.
- PG: migration up/down; kısmi unique index; günlük sınır sayımı (ulaşan failed
  sayılır, ulaşmayan sayılmaz); Worker SQL'leri PREPARE (`workerSqlCatalog`).
- PG (G5, değişmezlik): signal_id'li geç alım yazıldıktan sonra `v_signal_report`,
  `weekly_report_data` sinyal sayımı ve finals, `paper_positions` (shadow ve
  random), `signal_results` önceki anla birebir aynı.
- Worker vitest: /firsat ayrıştırma, buton → tutar sorusu, çift basma, günlük
  sınır, dispatch 4xx, yanlış chat; (G5) geç aldım akışı, b/l/u/f/y reddi, geri
  alma 24 saat ve satış engeli.
- Workflow testleri: firsat.yml secrets/trigger listeleri.
- Değişmezlik: `python -m src.backtest.run fingerprint` ve parametre özeti dal
  öncesi/sonrası aynı; mevcut tüm testler yeşil.

## Actions dakika etkisi (repo private, kota ayda 2.000 dk)
Sorgu başına 1 iş ≈ 1-2 dk (checkout, setup-python pip cache, pip install, ≤15
varlık fetch; iş dakikaya yuvarlanır), hata olursa alert +1 dk. Üst sınır günde 10
→ ayda en çok ~300-600 dk; gerçekçi kullanım (günde 1-3) ~30-180 dk. Mevcut
tarama/CI tüketimi G1'den önce Actions kullanım sayfasından okunup ROADMAP'e
yazılır; toplam kotayı aşma riski varsa günlük sınır düşürülür.

## ROADMAP.md güncellemesi (G0)
- "Şu an neredeyiz" tablosuna satır: "Geç giriş (Şu an ne alabilirim?) | plan
  hazır, dal test/gec-giris; main'e F3-f + savepoint sonrası".
- "Sıradaki adımlar"a madde: dal, yayınlar (Y1 = G1–G4, Y2 = G5, Y3 = G6), kural
  özeti, "asıl sinyal ölçümü değişmez" ilkesi, plan dosyası
  `docs/GEC_GIRIS_PLAN.md`, G0 ✅ tarih + hash.
- Gerçek işlem komisyonu maddesine (fee=0) not: "geç alım da aynı yoldan
  komisyonsuz yazılacak; bu madde çözülünce birlikte düzelir."

## Doğrulama
`pytest` (PG dahil CI), `npm test` (worker), `ruff`, fingerprint karşılaştırması,
`alembic upgrade/downgrade`; G7'de Telegram'da: tutarlı/tutarsız tutar, çift
basma, günlük sınır, boş liste, 18:10–18:30 metni; Y2'de geç aldım + geri al ve
geç alımda stop uyarısı.

## Verilen kararlar (26.12.2026)
İlk giriş = gölge girişi · pending listelenir, düğmesiz · tavan = %25 × (pozisyon
değeri + girilen tutar), nakit hariç; puana göre max_ratio=1, en fazla 5, artan
nakit kalır · taze fiyat, yazılmaz · geç ölçüm vadesi geç girişten · buton tutarı
sorar · geç alım geçerliliği alım tarihine göre · seans öncesi sorguda yalnız o
gün · günde 10 sorgu, Actions'a ulaşan sayılır · CoinGecko ATR = (fiyat − stop)/2
· repo private · ALINABİLİR ayrıntılı, diğerleri tek satır · giriş mumu yoksa
signals.price, olmalıyken yoksa VERİ YOK · kalite dışlaması VERİ YOK.

## G6 ölçüm tanımı
- `late_results`: gerçek geç alım; giriş = girilen fiyat/tarih, stop = sinyalin
  ilk stop'u, vade geç girişten (hisse/gümüş 20 işlem günü, kripto 30 gün).
- `opportunity_paper`: ALINABİLİR denen her sinyal için gölge; sinyal başına
  yalnız İLK ALINABİLİR sorgu; giriş = sorgu anından sonraki ilk mumun açılışı;
  aynı stop ve vade kuralı.
- İkisi ayrı tutulur; ikisi de karneye, haftalık karneye, rastgele kıyasa ve
  "50-100 sonuç" sayımına girmez. measure.py fonksiyonları değiştirilmeden
  çağrılır.

## Açık soru kalmadı
G2'de kanıtla kapatılacak tek teknik nokta: CoinGecko kaynaklı sinyalin kayıttan
güvenilir tespiti (madde 4); tespit edilemezse kullanıcıya sorulur.
