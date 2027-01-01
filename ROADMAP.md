# Befrom Yol Haritası

Kişisel, orta vadeli (1-4 hafta) yatırım fırsatı tarayıcısı. İlk 4-8 hafta
gerçek para yok, sadece izleme. Mesajlar yatırım tavsiyesi değildir.

## Şu an neredeyiz (01.01.2027)

| Bölüm | Durum |
|---|---|
| Faz 1, 1.5, 1.6: günlük tarama, güvenilirlik, zamanlama | bitti |
| Faz 2A, 2B, 2C: Telegram butonları, gölge portföy ve karne, yedekleme | bitti (birkaç küçük iş açık) |
| F3-a, F3-b, F3-c, F3-d, F3-e, F3-e2, süre sınırı: geriye dönük testin hazırlığı | bitti (main'de, sentetik prova yeşil) |
| F3-f: gerçek veriyle tek koşu | bitti (26.12): hisse kararsız, kripto kararsız |
| Savepoint dilimi (bilinen 1 ve 7: tek veritabanı hatası taramayı düşürmesin) | main'de (a78db0a) |
| Bölünme dilimi (düzeltilmemiş bölünmelerin canlı taramaya etkisi) | main'de (c16deff) |
| Kural geliştirme (v2) | ön kayıt onaylandı (30dd40d); D1 kurallar ✅ (6be2ace), D2 motor ve ölçüm ✅ (e8e31c0), D3 bootstrap, hüküm, rapor ✅ onaylandı (30.12.2026, 5af49da), D4 kilit, koşu komutu, workflow ✅ onaylandı (30.12.2026, 686aafe, CI düzeltmesi 1448949), D4b sağlamlaştırma ✅ (30.12.2026, 4f371d0; okuma kararlarının altısı onaylandı), D4c kayıttan önce düşen koşunun düzeltmesi ✅ onaylandı (30.12.2026, cf4bbcd); test/v2-plan main'e alındı (cf4bbcd; Test #92 ve Worker #34 yeşil); D5 ✅ (dondurma d05d7ef); D6 ✅ (01.01.2027): gerçek koşu 53189032663, deneme 1, teknik hatalı deneme yok; K1 KARARSIZ, K2 SINANMADI, K3 SINANMADI; D7 açılmıyor |
| Faz 3'ün geri kalanı (kural ağırlıkları, öğrenme), Faz 4 (panel) | bekliyor |

**F3-f sonucu:** hisse kararsız, kripto kararsız (gümüşe hüküm verilmez).
Gerçek para yok, kurallar değişmez, canlı izleme sürer (BACKTEST.md §12).
Koşu tekrarlanmaz (backtest/LOCK.json). Ayrıntı: docs/BACKTEST.md "Gerçek koşu
kaydı" ve backtest/results/51935948748/report.md.

**v2 sonucu (D6, 01.01.2027):** K1 KARARSIZ, K2 SINANMADI, K3 SINANMADI (sabit sıra K1'de
kırıldı: K1 rastgele alt ucu > 0 değil; K2 ve K3'ün sayıları yalnız keşif). K1: n = 1506;
rastgele farkı +0,369 puan (çeyrek aralığı -1,017 / +1,691), mevduat farkı +0,999 puan
(-2,254 / +4,517). D7 açılmıyor (yalnız GEÇTİ ya da İZLEMEYE DEĞER açar); varyant denenmez,
gerçek para yok, kurallar değişmez, canlı izleme sürer. Koşu tekrarlanmaz (backtest/v2/LOCK.json).
Ayrıntı: backtest/v2/results/53189032663/report.md.

**Sıradaki adımlar:**
1. ✅ Bölünme dilimi main'de (c16deff).
2. Kural geliştirme (v2): D0a ✅ ve D0 ✅ (29.12.2026, 68b213e). Ön kayıt onaylandı, tanımlar dondu (29.12.2026; iki düzeltme: §14 deneme
   kaydı hükümden sonra, §7 sırada kırılma payı ≤ %5; 30dd40d). D1 kurallar ✅ (6be2ace),
   D2 motor ve ölçüm ✅ (e8e31c0), D3 bootstrap, hüküm, rapor ✅ onaylandı (30.12.2026,
   5af49da; yalnız sentetik veri), D4 kilit, koşu komutu, workflow ✅ (30.12.2026, 686aafe, CI düzeltmesi
   1448949; yalnız sentetik veri; onaylandı), D4b sağlamlaştırma ✅ (30.12.2026, 4f371d0;
   paket sürümleri sabit, gerçek yolun başarılı hali, gerçek git ile kod dondurma, düzensiz veri; okuma
   kararlarının altısı onaylandı), D4c ✅ onaylandı (30.12.2026, cf4bbcd; deneme kaydından önce düşen
   gerçek koşunun fixes.json ile düzeltilmesi, C kararı; yeni dondurma yolu yok).
   test/v2-plan main'e alındı (cf4bbcd; Test #92 ve Worker #34 yeşil).
   D5 ✅ (provalar 53172370858 ve 53173568914; v2 zincir testi; dondurma d05d7ef, backtest/v2/frozen.json,
   kaynak koşu 51931110484). D6 ✅ (01.01.2027; test/v2-sonuc dalı, main'e alınmadı): gerçek koşu
   53189032663, deneme 1, commit d05d7ef, teknik hatalı deneme yok. K1 KARARSIZ, K2 SINANMADI,
   K3 SINANMADI. Sonuç dosyaları backtest/v2/results/53189032663/, kilit backtest/v2/LOCK.json.
   D7 açılmıyor; varyant denenmez, gerçek para yok, canlı izleme sürer.
3. test/v2-sonuc dalının gözden geçirilip main'e alınması (kullanıcı kararı).
4. Sonra geç giriş (test/gec-giris, docs/GEC_GIRIS_PLAN.md) ve "Kullanıcı notları
   (30.12.2026), v2'den SONRA".

**Bölünme dilimi (29.12.2026, main'de, c16deff):** hissede |kapanış değişimi|
%20'yi aşan en yeni kırılma, kırılma mumu dahil son 252 mumun içindeyken varlık
puanlanmaz ve rastgele havuza girmez. Ayrıntı ve bulgular Faz 3 bölümünde ("Bölünme
dilimi"). Eşik %20 kesin (Neon sorguları, 29.12.2026).

**Bekleyen işler:**
1. ✅ Bölünme diliminin main'e alınması (c16deff).
2. F3-c ve F3-d'de bulunan diğer 8 bilinen sorun ve savepoint diliminde bulunan
   aynı riskli yerler (Faz 3 bölümünde listeli; düzeltilmedi).
3. Açık pozisyonda bölünme: sahte stop ve sahte sonuç şimdilik yalnız uyarıyla
   görünür. Gerçek paradan önce KAP doğrulamalı kurumsal işlem kaydı (lot
   düzeltmesiyle birlikte; Temel kurallar, "Gerçek para öncesi zorunlu").
4. docs/RESTORE.md'nin elle denenmesi ve Neon tablolarının gözle kontrolü.

**Canlı ölçüm (01.01.2027):** 11 sinyal, 1 resmi sonuç (AHGAZ; rakamı teyit bekliyor);
hedef en az 50 resmi sonuç.

## Temel kurallar
- **Gerçek para kuralı:** Komisyon dahil hesapta hem rastgele portföyü hem
  net mevduatı (stopaj sonrası) yenen bir tablo görülmeden gerçek para
  kullanılmaz. Başlanırsa küçük tutarla başlanır.
- **Kural değişikliği:** 50-100 sonuç birikmeden puanlama kuralları
  değiştirilmez. 3-5 kötü sonuçtan sonra kuralları kurcalamak sistemi şansa
  göre ayarlamak demektir.
- **Tek ölçüm tanımı:** Tüm getiri hesapları Faz 2B 2. turdaki tek ölçüm
  tanımıyla yapılır (src/evaluation/measure.py); "50-100 sonuç" ve Faz 3
  karşılaştırmaları bununla sayılır.
- **Resmi sonuç:** signal_results'ta is_final=true satır. Gölge vadesi: hisse
  ve gümüşte 20 işlem günü, kriptoda 30 takvim günü; öncesinde stop/gap olduysa
  o çıkış. Sinyal başına bir tane. "50-100 sonuç" kuralı, karne ve Faz 3
  sayımları YALNIZ is_final=true satırları sayar; 5/10 (kripto 7/14) satırları
  ara bilgidir.
- **Gerçek para öncesi zorunlu (açık, karar bekliyor):** bedelsiz sermaye
  artırımı/bölünmede transactions'taki lot sayısı güncellenmez, Portföyüm ve
  "Senin" satırı değeri o oranda düşük görünür; temettü nakdi de
  kaydedilmez. Gerçek parayla başlamadan önce kurumsal işlem kaydı (lot
  düzeltmesi + temettü nakit girişi) çözülmüş olmalı. (c diliminde bulundu,
  21.12.)

## Sıradaki adımlar (23.12.2026 itibarıyla)
1. Faz 2A düzeltmesi (3 dilim) ve uçtan uca Telegram testi: tamamlandı (15.12)
2. Faz 2B 1. tur düzeltmeleri: tamamlandı (EVDS 23.12'de canlıda çalışıyor;
   bkz. 1. tur düzeltmeleri, EVDS)
3. Faz 2C yedekleme: tamamlandı (15.12)
4. Faz 2B 2. tur, dilim sırası: a1 ✅ → a2 ✅ → fiyat ölçeği ✅ → c (Portföyüm
   fiyat tarihi) ✅ → b (takip bloğu) ✅ → e (haftalık karne) ✅ → d (stop
   uyarıları) ✅ → g (temizlik: g1 karar etiketi ✅ → g3 mevduat
   geriye doldurma ✅ → g2 eski view'lar ✅ → g4 karne gönderim kanıtı ✅) → f
   (USD/TRY çapraz kontrol, dar kapsam) ✅ → push akışı (önce dalda test,
   bkz. Teknik notlar) ✅ → Sonuç Özeti ara ölçüm metni ✅ (23.12, fe742a7;
   is_final=false satırda "ara ölçüm, resmi sonuç değil" ve "Sonuç:" yerine
   "Şu an kıyasın üstünde/altında" ya da "Şu an kıyas yok", net < 0 ise
   "; net getiri sıfırın altında"; resmi sonuç metni aynen, hesap ve kayıt
   değişmedi; tests/test_outcome_message.py) → fikir: Telegram
   "Şimdi yeniden çalıştır" butonu; ~21.12 mum karşılaştırması
5. Faz 3 geriye dönük test (öne alındı, 2B 2. turdan hemen sonra): F3-a, F3-c,
   F3-b, F3-d, F3-e ✅ (main'de, sentetik prova yeşil); F3-e2 rapor düzeltmesi ✅
   (main'de); süre sınırı 240 dk ✅ (main'de, 2ed0373); F3-f ✅ (26.12, gerçek
   dondurma 51931110484 ve tek koşu 51935948748: hisse kararsız, kripto
   kararsız; gerçek para yok, kurallar değişmez)
6. İzleme sürer; 4-8 hafta sonunda gerçek para kararı (Temel kurallar'daki
   gerçek para kuralına bağlı)
7. 06.03.2027'den önce WORKER_GITHUB_TOKEN yenileme (o tarihte doluyor)
8. Ocak 2027 başı: mevduat stopaj oranı kontrolü
   (settings.deposit_withholding, şu an %17,5)

## Faz 1: Tarama, kayıt, sonuç ölçme ✅
- [x] BIST 100 + gram gümüş + 10 kripto günlük mum taraması
- [x] Puanlama, bütçe dağıtımı, Telegram özeti
- [x] Çift kayıt koruması
- [x] Kripto kaynak sırası: Binance data-api → BtcTurk → CoinGecko
- [x] evaluate workflow'u
- [x] İlk gerçek sinyal: AHGAZ 03.12.2026 (mum tarihi doğrulandı)

## Faz 1.5: Güvenilirlik ✅
- [x] Veri doğrulama, BIST %10 sıçrama kontrolü, kapanmış mum
- [x] Çapraz borsa: Binance-BtcTurk %1, CoinGecko %3
- [x] Tek transaction, healthchecks (bist, crypto, evaluate), test kapısı
- [x] CI'da gerçek Postgres 18.7 ile view testleri

## Faz 1.6: Zamanlama ve veri doğruluğu ✅ (06.12.2026)
- [x] Kripto beklenen mum UTC'ye göre (yanlış "eski veri" alarmı giderildi)
- [x] CoinGecko 00:00 UTC fiyatı doğru Binance mumuna hizalandı
- [x] Eşik aşan veya eski veri: sinyal yok, uyarıda "atlandı"
- [x] Uyarı özeti: yarıdan fazlasında aynı uyarı tek satır
- [x] Deploy güvenliği: önce alembic upgrade, başarısızsa deploy yok;
      Worker şema uyuşmazlığında çökmez
- [x] Python işleri şema uyuşmazlığında taramadan çıkar
- [x] Tek Worker cron (*/15) + kodda takvim + slot tablosu (0006)
- [x] GitHub cron'ları yedek; slot kilidi çift çalışmayı önler
- [x] BIST eski veride 1 saat sonra yeniden deneme, son deneme 21:00
- [x] Herhangi bir adım düşerse Telegram alarmı
- [x] Worker dispatch düzeltmesi (User-Agent), 9a62c84; canlıda doğrulandı 07-09.12
- [x] Canlı işlerden ruff/pytest çıkarıldı, test kapısı push CI'da; CI'da saat
      +30/+400 gün kaydırmalı koşu (saatli bomba yakalayıcı), 14154b4
- [x] Yedek cron, son deneme saati geçmiş slotu çalıştırmaz, ping atmaz
- [x] Worker tetiklemesi zamanında (07-09.12)
- [x] Testsiz canlı iş yeşil (12-15.12 tüm slotlar zamanında ve yeşil)
- [x] healthchecks cron moduna geçti (Europe/Istanbul, 15.12):
      bist 30 18 * * 1-5 / 3 sa, crypto 0 9,21 * * * / 90 dk,
      evaluate 0 19 * * * / 90 dk; report 0 20 * * 0 / 90 dk (21.12)

## Faz 2A: Etkileşim
- [x] Cloudflare Worker: Telegram webhook, butonlara anında cevap
- [x] Sinyal başına butonlar: Aldım / Farklı aldım / Almadım
- [x] 24 saat "Kararı değiştir", cevapsızda 1 gün sonra hatırlatma,
      3 gün sonra expired (hisse/gümüş işlem günü, kripto takvim günü)
- [x] Expired sinyalde 7 gün "Aslında karar verdim"
- [x] Alt menü: Portföyüm | Kaçırdıklarım | Karne | İşlem ekle
- [x] Ortalama maliyet (komisyon dahil), fazla satış reddi, tutarsızlık uyarısı
- [x] Düzeltme (15.12'de bulundu): işlem onayında SQL tip hatası
      (insertTrade $2; nakit/alış/satış hepsi düşüyordu), Almadım sonrası
      Kararı değiştir, sayı yazımı kuralı (nokta binlik, virgül ondalık,
      belirsizde sor), Worker sorgularının CI'da gerçek Postgres'te PREPARE
      testi, hata koduyla görünür hata kaydı; 3 dilim, migration yok
      (b48989c, b02ace8, 5582271 (deploy kapısı), 5cfb24a, aedcbd4, 40c7fdf)
- [x] Uçtan uca Telegram testi (nakit ekle, karar, kararı değiştir,
      fazla satış, Kaçırdıklarım, Karne; butonlar 1-2 sn) (15.12.2026, geçti)
- [ ] Neon tablolarını gözle kontrol

## Faz 2B 1. tur: gölge, kıyas, gümüş eşiği, bütçe
- [x] Gölge portföy: her sinyal karardan bağımsız, sonraki mumun açılışıyla
      sanal pozisyon; stop kırılınca veya en uzun vadede kapanır (hisse/gümüş
      20 işlem günü, kripto 30 gün); günlük snapshot
- [x] Kıyaslar: BIST 100, mevduat (TCMB EVDS, EVDS_API_KEY), dolar,
      gram altın (GC=F × USDTRY / 31.1035; not 23.12: XAU_GRAM yalnız
      hesaplanıyor, hiçbir ölçüm ya da kıyas okumuyor), rastgele seçim portföyü
      (aynı evren, seed kayıtlı)
- [x] Gümüş dinamik eşik: tatil boşluğunda gün sayısına göre, sabit %8
      yerine 20 günlük oynaklık
- [x] Bütçe varlık sınıflarına: hisse %60, kripto %25, gümüş %15
- [x] Portföy farkındalığı: payı %20'yi geçen varlığa yeni bütçe yok,
      yoğunlaşma uyarısı
- [x] Yedek cron ön kontrolü: süre kontrolü pip'ten önce, slot kontrolü
      pip'ten hemen sonra, indirmeden önce
- [x] Testlerde dış ağ engeli, test bağımlılıkları canlı kurulumdan ayrı
- [ ] İnceleme: 18:30 BIST mumu ile kesinleşmiş Yahoo mumu kapanış/hacim
      karşılaştırması; sonuçsuz, ilk yazım üzerine yazılmış; ilk görülen
      kapanış/hacim sütunu gölge portföy dilimine eklendi, ~21.12'de
      karşılaştırılacak (volume_spike etkileniyor mu)

### 1. tur düzeltmeleri (2. turdan önce)
- [x] Gümüş eşiği: boşlukta sınır = max(%8, std × √gün); şu an %8'in
      altına düşebiliyor (27.11.2026'da %4,96) + test (a9b7464)
- [x] EVDS teşhisi: loga HTTP durum kodu, seri adı, frekans, satır sayısı
      (anahtar asla loglanmaz); "veri_yok" nedenini bul ve düzelt. Teşhis
      logu eklendi (a9b7464); neden loglardan okunacak. Neden bulundu
      (15.12): EVDS_API_KEY GitHub secret'ı hiç tanımlanmamıştı, log
      'key başlığı=yok'. 15.12 akşamı anahtar alındı ve eklendi. 16.12 09:00
      logunda seri adı/satır sayısı görülünce kapanır; hâlâ 'yok' derse
      scan.yml env eşlemesi kontrol edilir. 243f4f3 ile eşleme düzeldi:
      20.12 09:00 logu 'key başlığı=var', ~21 sn sonra 'erişilemedi:
      URLError' (HTTP cevabı yok). Bağlantı teşhisi ✅ tamamlandı (21.12, 45dfa06):
      * Adres doğru: kod zaten evds3.tcmb.gov.tr/igmevdsms-dis'e gidiyor,
        anahtar 'key' başlığında. EVDS 3 "Web Service and API Usage"
        kılavuzundan (showDocument?docId=16) teyit edildi; anahtarsız/yanlış
        anahtar 403 döner. Kılavuz alan adlarını Serie_Code/Serie_Name/
        Frequency_Str diye yazıyor; okuma artık büyük/küçük harf duyarsız.
      * 'aralık=-' normal: serieList yalnız type ve code alır (kılavuz V.c);
        log 'aralık=yok (meta veri)' yazar. Tarih yalnız series çağrısında.
      * ~21 sn = eski 20 sn timeout + tek deneme: bağlantı kurulamadan zaman
        aşımı. Aynı istek yerelden (TR) 0,1 sn'de 403 döndü (anahtarsız),
        evds2 ve www.tcmb.gov.tr de açık. En güçlü açıklama TCMB'nin ABD/
        Azure IP'lerini (GitHub runner) düşürmesi; henüz kesin değil.
      * Loga eklendi: hata türü, e.reason (ör. 'TimeoutError: timed out'),
        host, deneme, geçen süre, timeout. Anahtar ve tam adres yazılmaz.
      * Açık timeout 15 sn + bağlantı hatasında 1 yeniden deneme (3 sn ara);
        HTTP cevabı (403 vb.) tekrar edilmez. En kötü ek süre ~33 sn.
      * Ayırt etmek için: "Kaynak tanı" workflow'una (elle) 'EVDS erişim
        (anahtarsız)' adımı (src/data/evds_probe.py): evds3, evds2 ve
        www.tcmb.gov.tr için DNS, TCP 443 süresi, HTTP kodu. evds3 403 →
        erişim var, sorun başka; evds3 zaman aşımı ama tcmb açık → EVDS'ye
        özgü engel; hepsi zaman aşımı → kurum düzeyinde IP/ülke engeli.
      * Engel kesinleşirse seçenekler (UYGULANMADI, karar bekliyor):
        (1) Cloudflare Worker'dan çekmek: anahtar Worker secret'ı olur,
        günlük cron yeter (seri haftalık); ama CF çıkış IP'leri de yurt
        dışı, aynı engele takılabilir: önce Worker'dan anahtarsız tek
        istekle denenir. (2) TR'de self-hosted runner veya küçük VPS:
        kesin çözüm, bakım/maliyet var. (3) Elle giriş: seri haftalık,
        Telegram komutu veya yerelden çalışan bir betikle oran yazılır.
        Hepsinde ölçüm tanımı değişmez; veri yokken deposit_return_pct
        NULL kalır.
      * ÇÖZÜLDÜ (23.12): kalıcı engel yok, EVDS canlıda çalışıyor. 23.12 09:02
        koşusunda durum=200, 154 gözlem geldi; signal_results'taki 4 satırın
        4'ünde mevduat dolu. Anahtarsız deneme GitHub'dan evds3'e 0,83 sn'de
        403 aldı. Önceki zaman aşımları aralıklıymış (15 sn timeout + 1
        yeniden deneme yeterli). Yukarıdaki seçenekler (Worker, VPS, elle
        giriş) gerekmedi; f'nin engeli kalktı. Hesap sürümü (calc_version)
        artırılmadı: mevduat aynı formülle hesaplanıyor, yalnız veri geldi.
- [x] AHGAZ gölge girişi: Kod doğru: giriş sonraki mumun açılışı (a9b7464
      testi). Yahoo'da 04.12 açılışı 46,24 ve 03.12 kapanışına eşit (04.12
      low da 46,24); veri tesadüfü. ALARK/BRSAN girişleri açılışla doldu
      (103,40 / 660,50). Kaçırdıklarım'ın sinyal fiyatını göstermesi 2. turda
      düzelecek.
- [x] Stopaj %17,5 teyit edildi (15.12.2026; 6 aya kadar vadeli TL mevduat,
      Temmuz 2025'ten beri). 11444 sayılı kararın kapsamı kaynaklarda çelişkili;
      oranın %15'e indirilmesi gündemde. Ocak 2027 başında yeniden kontrol;
      değişirse settings.deposit_withholding güncellenir.
- [x] 10-11.12 eksik BIST mumları: 08-15.12 her işlem gününde 101 hisse mumu
      var. 10-11.12 akşam koşuları test hatasıyla düşmüştü (14154b4); 11.12
      bist slotu 'dispatched' durumunda kaldı, son deneme saati geçtiği için
      zararsız.

## Faz 2C: Güvenlik ağı (2. turdan önce)
- [x] Haftalık pg_dump, BACKUP_PASSPHRASE ile gpg şifreli, Actions
      artifact 90 gün, Neon sürümüyle uyumlu pg_dump, Worker takvimine eklenir
      (a819b8d; pazar 04:00 TR, son deneme 07:00; yedek cron 0 1 * * 0 UTC;
      alarmlar sessiz bildirim; healthchecks 'backup' check'i cron 0 4 * * 0
      Europe/Istanbul grace 195 dk, HC_PING_BACKUP)
- [x] Geri yükleme her koşuda otomatik denenir: postgres:18.7'ye pg_restore +
      5 tablo sayım karşılaştırması; artifact yalnız doğrulamadan sonra
      yüklenir. İlk yedek 15.12.2026, 1,37 MB, doğrulandı. Elle geri yükleme
      rehberi docs/RESTORE.md (boş veritabanına).
- [ ] docs/RESTORE.md bir kez elle denenecek (Neon branch'inde boş
      befrom_restore veritabanı)

## Faz 2B 2. tur: takip, kaçırdıklarım, stop, karne
- [x] İlk dilim, TEK ÖLÇÜM TANIMI. a1 ✅ tamamlandı (19.12, 0a2bd84; CI Test
      #53 ve deploy Worker #15 yeşil, canlıda 0009_measure). a2 ✅ tamamlandı
      (19.12, fe74fca; CI Test #54 ve deploy Worker #16 yeşil, Telegram'da
      rakamlar elle teyitli): Kaçırdıklarım, Detay ve Karne v_signal_tracking /
      v_signal_report'tan okur. Tanım: tüm getiri hesaplarında giriş fiyatı
      sinyal günü kapanışı değil, gölge portföydeki gibi sinyal mumundan
      sonraki mumun AÇILIŞIDIR; çıkış/stop gölge kuralıyla (gap'te açılış,
      değilse low stopa değdiyse stop); komisyon düşülür. Kapsam:
      Kaçırdıklarım, sinyal detayı, takip bloğu VE evaluate'in "Sonuç Özeti"
      mesajı (5/10/20 işlem günü getiri, en yüksek/en düşük,
      Başarılı/Başarısız). Bulgu: 16.12 Sonuç Özeti'nde ALARK -%1,16 ve BRSAN
      %2,64; sinyal günü kapanışı (103,80 / 662,00) bazlı. Açılış bazlı
      (103,40 / 660,50) olsa yaklaşık -%0,77 ve %2,88 çıkardı. Kodda teyit
      edildi (19.12): runner.py evaluate'i measure()'a Decimal(signal.price)
      veriyor; komisyon ve stop yok, kıyas da sinyal günü kapanışından.
      "50-100 sonuç" kuralı ve Faz 3 karşılaştırmaları bu tek tanımla sayılır.
      Kararlar (19.12): hesap Python'da, sonuç kayıtlı alanlarda (signal_results,
      paper_positions mark alanları), view'lar yalnız okur; komisyon settings'te
      tek yön (hisse %0,20, kripto %0,20, gram gümüş %1,00), kıyastan komisyon
      düşülmez, rastgele portföye aynı komisyon; kıyas aynı çıkış gününe kadar;
      başarı = net > 0 ve net > kıyas; deposit_return_pct saklanır, başarıya
      girmez; signal_outcomes arşivde kalır, silinmez; eski rakamların yeni
      karşılığı bir kez "Ölçüm tanımı güncellendi" mesajıyla gider; oran
      değişince yeniden hesap run_logs.notes'a yazılır.
- [x] Takip bloğu: her tarama mesajının altında (BIST taramasında hisse ve
      gümüş, kripto taramasında kripto) gölgede açık olan her sinyal için:
      sembol, öneri tarihi, önerilen fiyat, giriş (ertesi mum açılışı), son
      kapanış ve tarihi, değişim %, önerilen lotla "alsaydın ±X TL", kararın
      (aldın / almadın / karar yok), stopa uzaklık %. Aldıysan satır gerçek
      portföydeki adet ve maliyetinle kâr/zararı da gösterir. En fazla 10
      satır (en yeni önce), fazlası "ve N sinyal daha"; Telegram 4096
      karakter sınırında bölünür. Hesap gölgeyle aynı kural, ayrı hesap yok.
- [x] Takibi biten sinyal: stop veya vade dolunca bir kez sonuç satırı
      ("ALARK takibi bitti: stop, 14 günde -%5,2, alsaydın -167 TL")
- b ✅ tamamlandı (21.12, bd3c86c; CI Test #57 ve deploy Worker #18 yeşil). Migration yok
  (paper_positions.closed_notified_at 0009'dan beri vardı, ilk kez kullanıldı);
  Worker'a dokunulmadı. Kod: src/notify/tracking.py (saf metin),
  Repository.list_tracking / real_positions / finals_without_shadow /
  claim_closed_notices / release_closed_notices, runner.attach_tracking.
  * Takip bloğu tarama özetinin altına eklenir; BIST'te hisse+gümüş, kriptoda
    kripto. Kapanmamış gölge (waiting_entry/open, ya da henüz gölgesi yok),
    tüm kararlar; o koşuda yazılan sinyaller hariç. Blok run()'da
    sync_shadow'dan SONRA kurulur (önceden kurulsaydı bir önceki koşunun
    mark'larını gösterirdi). Okuma savepoint içinde; hata taramayı düşürmez,
    özete "⚠️ Takip bloğu okunamadı" ve errors'a stage "takip".
  * Kaynaklar ayrı: gölge rakamları yalnız v_signal_tracking (öneri ölçeği,
    komisyon dahil); "Senin (gerçek fiyat, komisyonsuz, tüm alımların)"
    satırı yalnız v_positions (gerçek ölçek, Worker fee=0 yazdığı için
    komisyonsuz). Ölçek ≠ 1 ise satırın altına Worker Detay'ıyla birebir not.
    Karar aldın ise "alsaydın" yerine "öneriyle" yazılır (blokta ve takip
    bittide).
  * "🏁 Takip bitti" evaluate koşusunda ayrı mesaj (kullanıcı kararı 21.12):
    resmi sonuç (is_final) + gölge satırında closed_notified_at IS NULL. Tek
    UPDATE ... WHERE closed_notified_at IS NULL RETURNING ile iddia; mesaj
    yalnız dönen satırlardan. Telegram düşerse yalnız gitmeyen mesajın
    iddiası aynı damgayla geri alınır, sonraki koşu yeniden dener. Kalan
    risk: Telegram teslim edip hata dönerse bir kez çift mesaj; geri alma da
    düşerse o satır hiç gitmez (loglanır). Süre: hisse/gümüşte giriş-çıkış
    arası saklı mum sayısı (seans takvimi gümüşte TR tatil mumlarını
    kaçırırdı), kriptoda takvim günü.
  * İlk koşuda o ana kadarki resmi sonuçlar sessizce işaretlenir (kullanıcı
    kararı), run_logs.notes "takip bitti geriye doldurma: N ...".
  * Gölge satırı olmayan resmi sonuç "takip bitti" alamaz: kurgu yapılmaz,
    errors'a stage "takip_bitti" ve notes'a sayı yazılır. Bu errors'a girdiği
    için evaluate koşusu "partial" olur ve healthchecks fail ping alır;
    çözülene kadar her gün görünür.
- [x] Portföyüm: her pozisyonda son kapanışla güncel değer, gerçekleşmemiş
      kâr/zarar TL ve %, toplam portföy değeri ve nakit; fiyatın tarihi yazılır
      (anlık değil, günlük kapanış). c ✅ tamamlandı (21.12, 0ebaff7).
      Migration yok: v_positions.last_close_date 0009'dan beri var,
      POSITIONS_SQL yalnız bu sütunu da okur (katalogda zaten, CI PREPARE eder);
      Python şema kontrolü etkilenmez (alembic head 0010_price_scale kalır).
      Ekran: "Son kapanış 200 TL (18.12 kapanışı)", altta "Fiyatlar günlük
      kapanış, anlık değil." Bayatlık (worker/src/calendar.ts, Europe/Istanbul):
      beklenen son kapanış Python session_date ile aynı kural (seans gününde
      18:10'dan önce önceki seans; hafta sonu/tatilde son seans); kripto dünkü
      UTC mumu. Gecikme = kapanıştan sonra beklenen güne kadar geçen seans
      (kripto takvim günü); 3 ve üstünde "⚠️ N işlem günü eski" ve toplamın
      altında uyarı satırı. Hafta sonu ve tatil bayat sayılmaz. Tatil listesi
      holidays TR'nin kopyası (2026-2028); tests/test_worker_calendar.py
      eşitliği ve 18:10'u kontrol eder. Ölçek: Portföyüm gerçek ölçektir
      (price_history'nin en yeni mumu, maliyet gerçek işlemlerden); öneri
      ölçeği yalnız sinyal rakamları içindir, burada uygulanmaz, çelişki yok.
      Bulgular: (1) bedelsiz/bölünme ve temettü kaydı → Temel kurallar,
      "Gerçek para öncesi zorunlu" maddesine taşındı. (2) "Senin" satırı
      gerçek ölçekte: b'de uygulandı.
      Rapor (21.12, düzeltme yok): 18.12 cuma TUPRS sinyalinin girişi kodda
      21.12 pazartesi açılışıdır: signal_date = mum tarihi (18.12), giriş =
      tarihi signal_date'ten büyük ilk mumun açılışı (measure.forward_candles,
      tarih sırası; hafta sonu BIST mumu yok, 21.12 tatil değil). 21.12 mumu
      18:30 taramasında yazılana kadar gölge waiting_entry kalır. Not: mumlar
      seans gününe göre süzülmez; price_history'de hafta sonu satırı olsaydı
      giriş o olurdu (Yahoo BIST'te üretmiyor).
- [x] Kaçırdıklarım: "alsaydın +X TL (%Y)", stop olur muydu, toplam
      (giriş = sonraki mumun açılışı, stop low ile ve gap kuralıyla); komisyon
      dahil, süresi dolanlar "süresi doldu" etiketiyle (a2, fe74fca)
- [x] Sinyal detayı: giriş, bugün, en yüksek/en düşük, stop durumu, kıyaslar
      (a2, fe74fca)
- [x] Stop uyarıları butonlu, yalnız gerçekten tutulan pozisyonlar için
      (v_positions; gölge/rastgele değil). d ✅ tamamlandı (21.12, e15a6fd; CI #58'de
      e'nin test kurulumu yüzünden kırmızı, geri alındı; yeniden uygulandı
      eb49c0d, test düzeltmesi 076d591). Migration 0011_stop_alerts (yalnız yeni tablo), Worker
      EXPECTED_REVISION 0011. Şu an gerçek pozisyon yok: canlıda görünür etki yok.
  * Etkin stop: pozisyon dönemindeki (lot en son sıfıra indikten sonra)
    sinyale bağlı alımların stoplarından gerçek ölçekte EN YÜKSEĞİ
    (signals.suggested_stop_price × gölge scale_factor; NULL → 1). Ölçek ≠ 1
    ise mesajda öneri ölçeğindeki stop ve çarpan yazılır.
  * Elle (sinyalsiz) alım: stop uydurulmaz; dönem başına bir kez "stop yok"
    mesajı (butonsuz).
  * Kırılım penceresi: dönemin son uyarısının mumundan (yoksa dönem başından)
    sonraki mumlar, en fazla son 5 seans (kripto 5 gün). Tetik: en düşük
    low ≤ etkin stop. Kırılım günü yazılır; en yeni mum değilse "(tarama
    kaçmış olabilir)". Gap'te açılış satırı.
  * Tekrar: aynı TR günü ve aynı mum için en fazla bir uyarı (iki unique
    index); sonra ancak en düşük low ≤ son uyarı low'u × 0,97 (basamak,
    susturmayı deler) ya da 5 seans geçince.
  * [Sattım] mevcut s:{asset_id} satış akışı (fiyat/lot sorar, gölgeye
    dokunmaz). [Tutuyorum] h:{alert_id}: 5 seans susturur (eski tanım "o günün
    uyarısını kapatır" kullanıcı kararıyla değişti); Worker holdAlert SQL'i
    processed_updates claim deseninde, workerSqlCatalog'da.
  * Bir kez gönder: satır gönderimden önce yazılır (claim), Telegram
    gönderemezse silinir (susturulmuş satıra dokunulmaz). Okuma hatası
    taramayı düşürmez: errors stage "stop_uyari".
  * Her BIST ve kripto taramasında run_logs.notes'a "stop kontrolü (...): N
    gerçek pozisyon, M bağlı stop, K stopsuz, U uyarı, S susturulmuş" (0
    pozisyonda da; canlı kanıt).
  * Kalan sınırlar: geriye bakış 5 seans (daha uzun kaçan tarama eski kırılımı
    görmez); gerçek alımlar komisyonsuz; bedelsiz/bölünmede lot sapar (Gerçek
    para öncesi zorunlu); Telegram teslim edip hata dönerse bir kez çift
    uyarı mümkün.
- [x] Haftalık karne (pazar 20:00, son 21:00; yedek cron 0 17 * * 0 UTC;
      healthchecks report check cron 0 20 * * 0 Europe/Istanbul grace 90 dk,
      HC_PING_REPORT): tutma oranı, ortalama getiri, kıyaslar, en iyi/en kötü,
      kural bazında başarı, senin seçimlerin vs sistem, 50 sonuç altında
      güvenilmezlik uyarısı. e ✅ tamamlandı (21.12, b7a8bcf). Migration yok.
  * Zamanlama: "report" slotu src/jobs/calendar.py RULES ve
    worker/src/schedule.ts'te (CI ikisini karşılaştırır); yeni test takvimdeki
    her cron'un workflow schedule'ında ve iki "Mod" case'inde olduğunu
    kontrol eder (önceden yoktu). Worker scan.yml'e mode=report gönderir;
    scan.yml mode seçeneklerinde report var (yoksa 422). run_slots ile
    idempotent; yedek cron aynı slotu almaz, 21:00 sonrası backup_gate atlar.
    HC_PING_REPORT scan.yml'in Çalıştır ve Test uyarısı adımlarında;
    test_workflow_secrets kapsıyor. Elle "all" koşusunda karne GİTMEZ.
  * report modu yalnız okur: tarama, evaluate, EVDS yenilemesi, gölge senkronu
    yok. Hafta = slotun planlanan gününün pazartesi→pazarı. Okuma/metin
    hatasında yarım karne gönderilmez; koşu düşer (healthchecks fail, alert).
  * Kaynaklar: resmi sonuçlar signal_results (is_final) + v_signal_tracking;
    bu hafta ve açık takip v_signal_tracking; rastgele kapanmış book='random'
    (tek istisna, kullanıcı kararı); gerçek işlemler v_realized_pnl. Ortalamalar
    basit aritmetik. Kıyas/mevduat yalnız dolu sonuçlardan, "(X/Y sonuçta)";
    hiç yoksa "veri yok". Kıyası olmayan sonuç is_success'te başarısız
    sayılır; karnede "(K sonuçta kıyas yok, başarısız sayıldı)" yazılır.
  * Rastgele eşleşmesi tarih + sınıf ile: random satırında sinyal/grup
    bağlantısı yok (signal_id NULL). Yalnız resmi sonucu olan sinyallerin
    (sınıf, gün) çiftlerindeki kapanan rastgeleler sayılır; aynı gün/sınıfta
    henüz sonuçlanmamış sinyal varsa o günün tüm kapanan rastgeleleri girer.
    Kesin eşleşme için ileride random satırına grup bağlantısı (migration).
  * Seçimlerin vs sistem: resmi sonuçlar Aldıkların / Almadıkların / Karar
    yok / Tümü (öneri lotuyla, komisyon dahil) + gerçek işlemlerin
    gerçekleşen K/Z'si + komisyon notu (her karnede). Kural bazında başarı
    ve kural değişikliği önerisi YOK (kullanıcı kararı; kural bazında başarı
    50 sonuç birikince ayrı dilimde). Ek: en iyi/en kötü, sınıf bazında.
  * Resmi sonuç 0 iken: Bu hafta + açık takip + "Resmi sonuç henüz yok ..." +
    gerçek işlem satırı + komisyon notu + "Örneklem küçük (0/50)".
  * Worker Karne'deki "yakında" satırı → "her pazar 20:00'de mesajla gelir."
- [ ] Reel getiri: EVDS'den TÜFE (aylık) çekilir; karnede sonuçlar
      enflasyondan arındırılmış olarak da gösterilir (mevduat kıyasının
      tamamlayıcısı).
- [x] Menüdeki Karne: Aldın / Almadın / Süresi doldu / Cevapsız ayrı satırlar
      (a2, fe74fca)
- [x] Bulgu (19.12): AHGAZ (signal_id 1, 03.12) karar özelliğinden (0004,
      04.12 00:21) önce yazıldığı için karar satırı hiç yoktu; v_signal_report
      signal_decisions'tan saydığı için Karne'de hiç görünmüyordu (a1'de
      anlam değişmedi, view metni 0005 ile birebir). Düzeltme (a2, fe74fca):
      evaluate her koşuda karar satırı olmayan sinyale pending açar, ardından
      mevcut süre kuralı uygular (AHGAZ → Süresi doldu); idempotent, sayısı
      run_logs.notes'a yazılır.
- [x] Fiyat ölçeği ✅ tamamlandı (19.12, 8f95754; migration
      0010_price_scale). Sorun: Yahoo yf.download(auto_adjust=True)
      temettü/bedelsiz sonrası 2 yıllık geçmişi geriye dönük ölçekler;
      upsert_prices eski mumların üzerine yazar; saklanan mutlak fiyatlar
      (signals.price/stop, gölge/rastgele satırları, signal_results) eski
      ölçekte kalır → sahte stop ve sahte kâr/zarar. AHGAZ 18.12 düşüşü gerçek
      taban, ölçek sorunu değil (19.12 teyit). Gerçek portföy etkilenmez.
      Çözüm "öneri ölçeği" (src/evaluation/scale.py): sinyal (ve rastgele
      pozisyon) ilk senkronda ÇAPA yazar: sinyal gününden en az 5 seans
      (kripto 5 takvim günü) önceki kesinleşmiş 3 günün kapanışı (signals /
      paper_positions.scale_anchor). Ölçek = güncel kapanış / çapa (medyan);
      mumlar ölçeğe bölünür, yürüyüş stop ve lot değişmeden yapılır.
      Kararlar (19.12): söylenen rakamlar (giriş, stop, çıkış) öneri ölçeğinde
      sabit; ölçek 1 değilse Detay'a not ("fiyat geçmişi ×0,979 düzeltildi…,
      son gerçek kapanış …"); saf ölçeklemede % ve TL değişmez (getiri =
      toplam getiri, temettü yeniden yatırılmış). Eşikler: ölçek 1'den %0,5
      içindeyse 1; oranlar arası fark %0,2'yi aşarsa tutarsız
      (price_revision); kesinleşmiş gün = 5 seans; eski sinyalde geriye
      doldurmada sinyal günü kapanışı signals.price'tan %1'den çok saparsa
      çapa o oranla düzeltilir. Tespit: _store_prices üzerine yazmadan önce
      kesinleşmiş ortak günleri karşılaştırır; sapan günler en eski kesintisiz
      blok ve tekdüzeyse price_rescale, değilse price_revision
      (data_quality_issues). Taramada uyarı yalnız gölge, rastgele ya da
      sonuç satırı olan varlık için, kayıt başına bir kez. Kapanmış gölge ve
      rastgele satırlar ve signal_results her koşuda güncel mumlardan yeniden
      yürünür (MEASURE_VERSION 3, ilk koşuda sessiz yeniden hesap +
      run_logs.notes). Resmi (is_final) satır değişirse bir kez "🔁 Sonuç
      düzeltildi" mesajı; ara satır değişimleri yalnız run_logs.notes.
      BİLİNEN SINIR (otomatik çözülmez): hak düşümü çapa günleri ile sinyal
      günü arasına düşer ve Yahoo düzeltmeyi sinyal yazıldıktan SONRA
      uygularsa, çapa ölçeklenir ama signals.price zaten hak düşümü sonrası
      fiyattır; sahte ölçek oluşur (giriş ve sonuç ölçek kadar şişer). Bu
      durumda scale_factor, price_rescale/price_revision kaydı ve Detay notu
      görünür kalır; tests/test_scale.py davranışı belgeler.
- [x] View değişiklikleri geriye uyumlu: önce sütun ekle, Worker okur, eski
      sütun sonraki dilimde silinir; migration ve Worker aynı commit. a2'den
      (fe74fca) sonra Worker ve Python v_missed_signals'ı ve
      v_signal_report.unanswered'ı okumuyor (git grep: fe74fca, bd3c86c,
      b7a8bcf, e15a6fd, 076d591'de 0 eşleşme). g2 ✅ tamamlandı (23.12, 43ea3db;
      canlıda, 0012 23.12'de elle uygulandı): migration 0012_drop_legacy_views v_missed_signals'ı
      siler, v_signal_report'u unanswered olmadan yeniden kurar (DROP + CREATE,
      CASCADE yok). downgrade son tanımları kurar: v_missed_signals 0004 MISSED,
      v_signal_report 0009 REPORT_V2. signal_outcomes silinmedi (arşiv). Worker
      EXPECTED_REVISION 0012; deploy_worker.yml varlık listesinden
      v_missed_signals çıktı; workerSqlCatalog değişmedi (Karne sorgusu aynı).
- [x] g1 karar etiketi: takip bloğu ve "takip bitti" satırında süresi dolmuş
      karar "süresi doldu" yazar; bekleyen ya da karar satırı olmayan "karar
      yok" kalır. g1 ✅ tamamlandı (23.12, a9ba2c3; canlıda).
- [x] g3 mevduat geriye doldurma (migration yok): evaluate, deposit_return_pct
      NULL olan kayıtlı sonuçları (bütün ufuklar, resmi dahil) oranlar varsa
      doldurur (fill_deposit: yalnız NULL satır, başka kolon değişmez; bildirim
      ve "takip bitti" tekrar gitmez; sayı run_logs.notes'a "mevduat geriye
      doldurma: N sonuç"). Dönem kuralı: save_result yeni mevduat NULL iken eski
      değeri yalnız giriş ve çıkış tarihi aynıysa korur; dönem değiştiyse yeni
      değer (NULL dahil) yazılır. Yaş sınırı 21 gün (aşağıda Teknik notlar).
      Hesap sürümü artırılmadı (formül aynı, yalnız veri/kapsama kuralı).
      Düzeltme (23.12): yazım sırasında "canlıda dolu mevduat yok, EVDS hiç
      başarılı olmadı" denmişti; canlıda 23.12 09:02'den beri EVDS çalışıyor
      ve 4/4 satırda mevduat dolu (yukarıda EVDS maddesi). calc_version yine
      artırılmaz. g3 ✅ tamamlandı (23.12, a34d28a; canlıda).
- [x] g4 karne gönderim kanıtı ve token maskeleme: 21.12 16:49 elle Tarama
      #132 (report) "success" dedi ama karne bulunamadı; o zaman başarılı
      gönderim hiç loglanmıyordu, neden koddan kanıtlanamadı (bilinmiyor).
      * Her gönderim loglanır: "Telegram gönderildi: <etiket>, N parça,
        message_id=[...]"; boş mesaj "atlandı" diye loglanır. Token ve chat
        id loglanmaz.
      * report: karne gönderilen listede yoksa ya da Telegram hata verirse
        koşu failed, slot failed, healthchecks'e fail (başarı pingi gitmez);
        slot "done" ancak karne gittikten sonra yazılır. Gönderim sürerken
        slot running kalır: Python claim_slot running'i almaz, Worker
        MARK_DISPATCHED_SQL done'ı ve 30 dk içinde güncellenmiş running'i
        ezmez (eskiden 30 dk sonra running'i ezebiliyordu). Bilerek atlama
        (şema güncel değil, slot zaten alınmış) sebebiyle loglanır.
      * BULGU: requests hata metinleri /bot<TOKEN>/ adresini içeriyordu ve
        loga ve run_logs.errors'a gidebiliyordu. Artık Telegram hataları
        TelegramError'a çevrilir (zincir kesik, from None), log biçimleyicisi
        (traceback dahil), retry uyarısı ve errors kaydı redact() ile
        maskeler; healthchecks ping adresleri de (hc-ping.com/<uuid>).
      * Yeniden deneme değişmedi: with_retry her hatayı 3 kez dener (2 sn,
        4 sn); 429/retry_after'a özel davranış yok (bugün de yoktu).
      * Worker yeniden deploy edilmeli (MARK_DISPATCHED_SQL ve dispatch.ts).
      g4 ✅ tamamlandı (23.12, 3faaed5; canlıda).
- [ ] Fikir (g'den sonra): Telegram'a "Şimdi yeniden çalıştır" butonu.
      Worker workflow_dispatch tetikler, yalnız evaluate modu; günde birkaç
      kez sınırı; zamanlanmış koşu sırasında kilitli; yalnız kapanmış mumu
      ölçer (açık mum ölçülmez).
- [x] TCMB resmi USD/TRY kuru (EVDS) ile Yahoo USDTRY=X çapraz kontrolü; fark
      eşiği aşarsa veri uyarısı (dolar ve gram altın kıyası için). Eşik %2,
      yalnız uyarı, gümüş sinyali engellenmez; hafta sonu/tatilde en son
      yayınlanmış TCMB günüyle karşılaştırılır, gün farkı 3'ten büyükse
      karşılaştırma yapılmaz ve loglanır; uyarıda iki tarih de yazılır.
      f ✅ tamamlandı (23.12, 21170c8; canlıda), dar kapsam:
      * Yalnız BIST taramasında, son kapanmış Yahoo USDTRY mumu ile TCMB
        döviz alış (aday seri TP.DK.USD.A.YTL) karşılaştırılır. Fiyatın tek
        kaynağı Yahoo kalır: TCMB değeri price_history'ye yazılmaz; puan,
        sinyal, gram gümüş, dolar kıyası, signal_results ve gölge değişmez.
        Migration yok; Worker değişmedi.
      * Seri kodu varsayılmaz: her çağrıda serieList ad ve frekansı
        doğrulanır (Türkçe harfe dayanıklı: İ/i, I/ı, Ş/ş). Ad "ABD Doları"
        ve "Alış" (efektif değil), frekans iş günü/günlük değilse atlanır.
        İlk canlı BIST logundaki "EVDS kur seri ... ad=... frekans=..."
        satırıyla doğrulanacak.
      * İleriye bakma: D tarihli kur yalnız koşu D 15:30 TR ya da sonrasıysa
        kullanılır; mumdan sonraki tarihli gözlem kullanılmaz. DOĞRULANACAK:
        EVDS'deki tarihin ilan günü mü geçerlilik günü mü olduğu canlıda
        doğrulanmadı (TCMB gösterge kuru D günü ~15:30 ilan edilip ertesi
        gün işlemlerinde geçerli olabilir); kural ilan günü varsayımına
        göre yazıldı, ilk loglardaki tarihlerle kontrol edilecek.
      * Taşıma: tarihi mum günü ya da öncesi olan en yeni gözlem; en fazla
        3 takvim günü (fx_check.FX_MAX_GAP_DAYS), aşılırsa "atlandı (TCMB N
        gün eski: tarih / tarih)". Uzun bayramlarda kontrol atlanır.
      * Sonuç her BIST koşusunda run_logs.notes'a: "USD/TRY kontrol: tamam |
        AYRIŞTI | atlandı (sebep) · ... · fiyat kaynağı Yahoo".
      * Ayrışma (> %2; tam %2 uyarı değil): data_quality_issues'a
        fx_divergence, excluded_until boş (sinyal engellenmez), iki kaynak,
        iki tarih, iki değer; mum günü başına bir Telegram uyarısı.
      * EVDS'ye ulaşılamaması, HTTP hatası, seri doğrulanamaması ve toplam
        40 sn süre sınırı yalnız not düşer: errors'a yazılmaz, koşu success
        kalır, healthchecks'e fail gitmez. errors (stage kur_kontrol) yalnız
        beklenmeyen kod hatası için.
      * Bulgular: kontrol, gümüşün %8 sıçrama sınırının altında kalan %2–8
        arası Yahoo kur hatalarını görünür kılar. TCMB alış ortalama kurun
        biraz altında ve saatler farklı (TCMB ~15:30, Yahoo gün sonu); sert
        kur günlerinde veri hatası olmadan uyarı çıkabilir. Gram altın
        kapsam dışı (tüketicisi yok). Kaynağı TCMB'ye çevirmek ayrı karar:
        gümüş puanını, sinyalleri ve kayıtlı sonuçları değiştirir, hesap
        sürümü gerekir; yapılmadı.
- [ ] Gerçek işlem komisyonu bu turun kapsamı dışında: Worker butonla alışta
      fee=0 yazıyor. Bu sürdükçe karnedeki "senin seçimlerin vs sistem"
      karşılaştırması sistem aleyhine eşitsizdir (sistem komisyon dahil,
      gerçek işlemler komisyonsuz); karnede bu tek satırla belirtilir
      (e diliminden beri her karnede yazılıyor; takip bloğunda "Senin"
      satırı da "komisyonsuz" der).

## Faz 3: Öğrenme
- [ ] Geriye dönük test (backtesting.py / vectorbt), komisyon dahil,
      eğitim/test ayrımı, hayatta kalan yanılgısı notu. ÖNE ALINDI: Faz 2B
      2. turdan hemen sonra. Gerekçe: 2 yıllık günlük veri mevcut; kuralların
      rastgele portföy ve net mevduat karşısında açıkça kötü olup olmadığını
      aylarca beklemeden görmek. Sonuçlar iyimser okunur, kesin kanıt
      sayılmaz (aşırı uyum, hayatta kalma yanlılığı, gerçek dışı dolum).
      Kararlar (23.12, plan onaylı; F3-b'de docs/BACKTEST.md'ye girer):
      * Tek kod: backtesting.py / vectorbt kullanılmaz; canlıdaki puanlama,
        filtreler, bütçe ve measure.py aynen çağrılır. Parametre arama yok.
      * İleriye bakma yok: D kararı yalnız D ve öncesi mumlarla, giriş ertesi
        açılış; kanıt testi: gelecek mumlar değişince geçmiş kararlar aynı.
      * Kıyas: aynı gün/sınıftan en az 1000 rastgele seçim (sabit tohum,
        rank_symbols), aynı komisyon ve stop; ayrıca BIST 100 / BTC / Dolar
        ve net mevduat. Ana ölçüt rastgele kıyas (hayatta kalma yanlılığı iki
        tarafa da yansır).
      * Güven aralığı: tarihe göre kümeli bootstrap; haftalık ve aylık küme
        birlikte hesaplanır, hüküm HER ZAMAN daha geniş olanla verilir.
      * Yıl kararlılığı: yalnız en az 10 resmi sonucu olan yıllar sayılır.
      * Bütçe: geçmiş düzeltilmiş fiyatlar bugünkünden çok düşük; 13.000 TL
        ile lot hesabı gerçekçi değil. Ölçüm yüzde getiriyle yapılır; bütçe ya
        da lot yüzünden düşen sinyal sayısı ayrıca raporlanır.
      * Hüküm bütün dönemle verilir; 2026 öncesi/sonrası ayrımı yalnız bilgi
        amaçlı. Gümüş için hüküm verilmez (tek varlık, rastgele havuz yok).
      * Hüküm sınıfları (eşikler F3-b'de onaylanır): açıkça kötü / başarılı /
        kararsız / yetersiz (sınıfta < 50 resmi sonuç). Kural bazında başarı
        gösterilmez.
      * Evren = canlı taramanın taradığı varlıklar: data/assets.csv'de aktif
        ve kıyas olmayanlar. 100 hisse (assets.csv:2-101) + gram gümüş
        (assets.csv:102) = canlı BIST taramasının 101'i (runner._scan:
        list_active(...) if not is_benchmark) + 10 kripto (assets.csv:108-117).
        Plandaki "106" yanlıştı: kripto dışı bütün satırları saymıştı; aradaki
        5 satır pasif/kıyas: XU100, USDTRY, SI=F, GC=F, XAU_GRAM
        (assets.csv:103-107, aktif=0). Endeks, kur ve pasif varlıklar evrene
        girmez; XU100, USDTRY=X, SI=F yalnız kıyas/hesap girdisi.
      * Canlıyı etkilemez: src/backtest/, yalnız elle çalışan workflow'lar,
        veritabanı adresi verilmez, sonuç artifact olarak iner.
      * Dilim sırası (23.12'de değişti): F3-a veri yoklaması ✅ → F3-c gün
        seçimini saf fonksiyona ayırma (canlı davranış aynı; sonuç üretmediği
        için ön kaydı bozmaz) ✅ → F3-b BACKTEST.md (ön kayıt, veri yoklamasından
        sonra) ✅ → F3-d motor ✅ → F3-e rapor + workflow ✅ → main'e alma ✅ → sentetik
        prova ✅ → F3-e2 rapor düzeltmesi ✅ → F3-f gerçek dondurma, koşu ve yorum.
      * F3-d ✅ tamamlandı (23.12, c7432ce, belge a52f8ff; test/f3-d dalı; 24.12'de
        main'e alındı): geriye dönük test motoru, yalnız sentetik veriyle sınandı,
        gerçek veriyle koşu YOK (ilk ve tek koşu F3-f). src/backtest/engine.py
        (birimler, bellek SelectionPort'u, Engine.decide/run_decisions/measure,
        gümüş karşı-olgusu), positions.py (measure_horizon sarmalayıcısı, %0
        stopajlı mevduat, tutma süresi en büyük kapanış değişimi), randoms.py
        (pick_random ile 1000 tekrar, havuz ölçüm önbelleği), output.py
        (birim başına signals.csv, days.csv, randoms.csv, manifest.json;
        deterministik, F3-e okur). Canlı kod değişmedi; kayıt yuvarlaması
        runner._price/_money ile. BACKTEST.md koşudan önce değişti (Değişiklik
        kaydı): kripto penceresi 500 mum, gümüş ileriye bakma + %5 kesim kuralı,
        bağımsız birimler, duyarlılık 2 tutma süresi, kripto tarama anı D+1
        09:00, kripto giriş saati yanlılığı, tek koşu kuralı.
        Kanıt testleri: (a) D sonrası mumlar değişince D ve öncesi kararlar
        ve rastgele seçimler aynı (hisse+gümüş ve kripto); (b) bilinen cevap
        (tests/test_backtest_known_answer.py, eşikler koşudan önce: saf
        rastgele |t| < 3, +%1 kayma t > 3, −%1 kayma t < −3, n ≥ 5); (c) canlı
        runner._scan ile ardışık günlerde aynı sinyaller ve aynı rastgele havuz
        (hisse+gümüş 29 seans, kripto 24 gün); (d) aynı tohum bayt bayt aynı
        dosyalar, başka tohum yalnız rastgele sütunları değiştirir; (e) elle
        hesap: ufuk, stop, gap, ölçülemeyen, iki stopajlı mevduat; ayrıca ölçüm
        diliminin canlı measure_horizon ile aynı sonucu verdiği.
        Bilinen cevap, ağır deneme (yerel, BACKTEST_HEAVY=1; 12 hisse,
        01.03-31.12.2024, 200 tekrar; 5 tohum, hepsi eşiği geçti; n, ortalama
        fark puanı, t): rastgele 101: 41, −2,21, −2,33; 102: 36, −0,37, −0,32;
        103: 30, +2,85, +1,88; 104: 38, −0,46, −0,43; 105: 42, −0,65, −0,60.
        Avantaj: 101: 37, +11,77, 5,03; 102: 35, +14,85, 6,97; 103: 17, +16,68,
        5,56; 104: 38, +9,45, 4,49; 105: 29, +18,18, 10,67. Zarar: 101: 15,
        −3,38, −5,94; 102: 15, −4,31, −6,65; 103: 12, −2,92, −4,61; 104: 14,
        −3,77, −5,79; 105: 14, −4,31, −7,18. Zararda fark küçük (stop kaybı
        sınırlar), avantajda sinyal sayısı düşer (yukarı kayan varlık sinyal
        vermeyi keser). CI'da tek tohum (101), 12 hisse × 4 ay: ilk deneme
        8 hisse × 3 ayda avantajda yalnız 3 sinyal verdi (n ≥ 5 şartı), boy
        büyütüldü; tohum ve eşik değişmedi. Yeni testler tek koşuda yerelde
        ~45 sn (CI'da 3 kez koşar).
        EŞİK FARKI (açıkça): F3-d planında saf rastgele için "|ortalama| ≤ 2
        standart hata", kayma için "fark > +5 puan / < −5 puan" yazıyordu.
        Uygulamada testi yazarken koşudan önce t eşiklerine geçildi: saf
        rastgele |t| < 3, kayma t > 3 / t < −3 (n ≥ 5). Plandaki eşiklerle ağır
        deneme şöyle olurdu: saf rastgelede tohum 101 KALIRDI (t = −2,33 > 2);
        +%1 kaymada 5 tohumun hepsi geçerdi (+9,45..+18,18); −%1 kaymada 5
        tohumun HİÇBİRİ geçmezdi (−2,92..−4,31; stop kaybı sınırlıyor). Yani
        uygulanan eşik plandakinden gevşek; geçiş bu farka bağlı. Ek kanıt için
        saf rastgele 20 yeni tohumla koşuldu (aşağıda).
        EK DENEME (23.12, yalnız yerel, sentetik; ölçütler koşudan önce kullanıcıca
        sabitlendi): saf rastgele senaryo, YENİ tohumlar 201-220, 12 hisse,
        2024-03-01..2024-12-31, 200 tekrar; kod ve eşik değişmedi. Tohum başına
        (n, ortalama fark puan, t): 201 27 +0,276 +0,20 · 202 25 −1,190 −1,09 ·
        203 27 −1,112 −0,84 · 204 40 −0,914 −0,78 · 205 19 −1,708 −1,20 ·
        206 26 +1,525 +0,87 · 207 38 +1,799 +1,47 · 208 42 −0,662 −0,63 ·
        209 37 +0,443 +0,45 · 210 39 −0,499 −0,40 · 211 37 +1,657 +1,06 ·
        212 40 −0,854 −0,84 · 213 27 +0,316 +0,26 · 214 25 +1,772 +1,16 ·
        215 40 +0,193 +0,16 · 216 35 +1,281 +1,01 · 217 27 +0,583 +0,33 ·
        218 43 −0,384 −0,36 · 219 29 −1,105 −0,83 · 220 27 +2,334 +1,39.
        Toplam: 20 farkın ortalaması +0,187, standart hatası 0,270 (2 SH =
        0,541) → ölçüt 1 GEÇTİ (|0,187| ≤ 0,541). |t| > 2 çıkan tohum 0 (sınır
        4) → ölçüt 2 GEÇTİ. En büyük |t| 1,47 (207). Süre tohum başına ~21 sn.
        Süre (yerel, sentetik): motor varlık-gün başına ~10,7 ms (göstergeler,
        puan, kalite, pencere), bir günün 1000 tekrarı ~0,2 sn. Tahmin: BIST
        hüküm ~150 bin varlık-gün ≈ 27 dk + rastgele ≤ 5 dk; BIST bilgi ~190
        bin ≈ 34 dk + ≤ 7,5 dk; kripto ~17 bin ≈ 3 dk + ~1,5 dk. Tek çekirdekte
        ~80 dk; F3-e önerisi: tek iş, 2 süreç ((BIST hüküm + kripto) | BIST
        bilgi), 120 dk sınır, hüküm çıktısı önce yazılır; ~45-60 dk.
      * F3-e ✅ tamamlandı (24.12, d30f848 kod, 2bce41f belge; test/f3-e dalı;
        24.12'de main'e alındı): veri dondurma, hüküm, rapor ve iki elle workflow. Yalnız
        sentetik veriyle sınandı; gerçek veri İNDİRİLMEDİ, gerçek koşu YOK.
        BACKTEST.md koşudan önce değişti (Değişiklik kaydı 24.12): kesim 2026-12-22
        (bütün seriler, tam geçmiş), bootstrap ortalama tanımı ve doğrusal yüzdelik,
        yetersiz veren duyarlılık → kararsız, 50/10 sayımı ölçülebilir sinyalle
        (metin aynen; rastgele n ve düşen sayısı raporda), §13 eklemeleri (kilit,
        kod dondurma, kod hatası istisnası, teknik hata, rapor/bilgi tekrarı),
        §11'e kesim/ölçekleme yanlılığı.
        Kod (src/backtest/): bootstrap.py, verdict.py, report.py; freeze.py,
        bundle.py, synth.py (prova paketi tam sayılı; özeti
        backtest/prova_frozen.json, kural parmak izi dahil); lock.py, github.py,
        wf.py; safety.py, run.py. Workflow'lar: backtest_freeze.yml ("veri
        dondur") ve backtest_run.yml ("koşu"); ikisi de yalnız elle, varsayılan
        PROVA; gerçek onay `GERCEK DONDURMA` / `GERCEK KOSU <freeze_run_id>`;
        koşu adı PROVA / GERÇEK / RAPOR, türü belirlenemeyen gerçek sayılır.
        Koşuda hiç secret yok (yetki contents:read + actions:read), dondurmada
        yalnız gerçek adımda EVDS_API_KEY; DATABASE_URL hiçbirinde yok. İşler:
        guard → hukum (hüküm artifact'ı son adım) → bilgi (yalnız hukum başarılıysa)
        → rapor (hukum başarılıysa, bilgi düşse de). Artifact adları
        `<önek>-<iş>-a<run_attempt>`, saklama 90 gün. Hesap komutları ağsız ve fd
        düzeyinde sessiz: hata yalnız "HATA: Sınıf · dosya:satır (fonksiyon)".
        Testler (yeni): test_backtest_bootstrap (bilinen örnekler: {0},{1} → [0,1];
        [0,0,0],[1] → medyan ¼, döngü eşitliği), test_backtest_verdict (her hüküm
        sentetik signals.csv ile, sınırlar: 49/50, aralık tam 0, 9/10 sonuçlu yıl,
        yarı yıl, mevduat 49, %10,5 ve −%11, gümüş tam %5), test_backtest_report,
        test_backtest_freeze, test_backtest_lock, test_backtest_codefreeze (geçici
        git deposu), test_backtest_leak (alt süreç, numpy/pandas uyarıları,
        paralel iş; mutasyonla doğrulandı: fd yönlendirmesi kapatılınca kırmızı),
        test_backtest_e2e (sentetik uçtan uca; son ufuktan sonraki fazladan mumlar
        çıktıları bayt bayt değiştirmiyor; parmak izi her platformda aynı),
        test_workflow_backtest; test_backtest_engine'e aşağı yönlü sıçrama.
        Bulgular: (1) sıçrama ölçüsü kodda mutlak (positions.py
        `_max_close_change`, satır 99), BACKTEST.md ile uyumlu. (2) F3-d
        output.py birim manifest.json'unu Windows'ta CRLF yazıyordu (Linux'ta LF);
        platformdan bağımsız parmak izi için LF'ye çevrildi, Linux çıktısı
        değişmedi. (3) §9 manifest'te "veri indirme zamanı ve dosya özetleri"
        istiyordu; run_manifest.json'a donmuş paketten eklendi.
        CI süresi: yeni testler tek koşuda yerelde (Windows) ~61 sn; CI'da 3 koşu →
        ~3 dk ek (planda 2-2,5 dk denmişti; spawn süreçleri ve uçtan uca testler
        tahminden yavaş). Yerelde tam takım 577 geçti, 54 atlandı (24 views + 15
        worker_sql: yerelde TEST_DATABASE_URL yok; 15 bilinen cevap ağır deneme:
        BACKTEST_HEAVY yok).
        Actions dakikası tahmini: prova dondurma ~2, prova koşu ~10 (4 iş),
        gerçek dondurma ~5, gerçek koşu ~90 (duvar ~86: guard ~3, hukum ~36,
        bilgi ~45, rapor ~2; runner 1,5 kat yavaşsa ~135). Her iş 120 dk altında.
        Sırada (o günkü kayıt; ikisi de 24.12'de yapıldı): F3-d ve F3-e'nin main'e
        ileri sarılması (workflow_dispatch yalnız main'deki dosyayı görür;
        kullanıcı onayıyla), sentetik prova (önce veri dondur PROVA, sonra koşu
        PROVA), prova gerçek dondurmadan ÖNCE biter.
        F3-f: gerçek dondurma → backtest/frozen.json commit (dalda test, main) →
        main'e başka push yok → GERÇEK koşu → sonuç dosyaları ve LOCK.json commit.
      * F3-d ve F3-e main'e alındı (24.12, ileri sarma 10d5998..2bce41f; CI #70
        yeşil). Sentetik prova (Actions, elle, PROVA): veri dondurma 42 sn, koşu
        5 dk 52 sn, ikisi yeşil.
      * F3-e2 ✅ (24.12, 10ce9d8; test/f3-e2 dalı; 24.12'de main'e alındı): gerçek
        dondurmadan önce rapor düzeltmesi; yalnız src/backtest/report.py, testler
        ve belgeler. Hesap, hüküm, kilit, parametreler, prova_frozen.json ve kural
        parmak izi değişmedi. PROVA raporunda başlıkta ve özetin üstünde "PROVA -
        sentetik veri, sonuçların anlamı yok" (tür run_manifest.json'dan;
        belirlenemez ya da TUR ile çelişirse rapor yok). "Açıkça kötü" ölçütünü
        söyler. Okunur tablo adları (verdict.json aynen). Gümüşte "Rastgeleyi
        yenme" uygulanmaz: neden kodda doğrulandı (engine.py:306 rastgele havuzu
        (tür, gün) ile kurulur; evrendeki tek emtia XAG_GRAM, rastgele seçim
        sinyalin kendisi, fark 0; report.py `stats` kesin ">" ile 0 sayar). Yeni
        zincir testi: sıçrama, bütçe/lot düşen, ölçülemeyen, rastgele ortalaması
        olmayan ve gümüş kesim payı sıfırdan büyükken CSV → hüküm → rapor; hata
        bulmadı. Rapora sıçramada çıkarılan sonuç sayısı eklendi (önce yalnız n
        görünüyordu). BACKTEST.md §3'teki gümüş tarih tahmini kaldırıldı.
      * F3-f ✅ (26.12; test/f3f-sonuc dalı): gerçek dondurma 51931110484
        (commit 53dd989, paket 6afd7489…5a67, 115 dosya), backtest/frozen.json
        3f9df0a ile main'de; gerçek koşu 51935948748, deneme 1, commit 3f9df0a.
        Hüküm: hisse kararsız (1700 sonuç; rastgele −0,21, aylık aralık −0,78 /
        +0,38; mevduat −0,23, −2,04 / +1,78; 6 yılın 2'si pozitif), kripto
        kararsız (140 sonuç; rastgele +0,64, −3,42 / +5,37; mevduat +2,01,
        −4,21 / +10,31). Duyarlılıklar da kararsız. Gerçek para yok, kurallar
        değişmez. Sonuç dosyaları backtest/results/51935948748/ (artifact'lardan
        bayt bayt; days.csv ve randoms.csv alınmadı), kilit backtest/LOCK.json.
        Koşudan sonra bulunan, §3/§11'de olmayan canlı-test farkları ve
        bölünmeye benzeyen kırılmalar BACKTEST.md "Gerçek koşu kaydı"nda.
        Hisse sinyal sıklığı: ardışık 3 haftada ≤6 sinyal olan pencere oranı
        0,1699 (52/306). Sırada: savepoint dilimi main'e, sonra geç giriş Yayın 1;
        ayrı iş: düzeltilmemiş bölünmelerin canlı taramaya etkisi (önce CVKMD).
      * F3-f süre sınırı ✅ (24.12, 2ed0373; test/f3-f-timeout dalı; 24.12'de
        main'e alındı): backtest_run.yml'de hukum ve bilgi timeout-minutes 120 → 240
        (guard, rapor 15). Gerçek dondurmadan ve gerçek veri görülmeden önce;
        neden: ~36/~45 dk tahmini yerel sentetik ölçümden büyütüldü, Actions'ta
        gerçek boyutta ölçülmedi ve dondurmadan sonra workflow değiştirilemez (kod
        dondurma, lock.py FREEZE_ALLOWED/FIX_ALLOWED). Kural, parametre, tohum,
        ölçüm değişmedi; parametre özeti ve kural parmak izi aynı. Yukarıdaki
        "120 dk sınır" ve "Her iş 120 dk altında" notları o tarihteki kayıttır.
        Sırada (o günkü kayıt): bu dalın main'e alınması (yapıldı, 24.12), sonra
        gerçek dondurma (freeze_commit, dondurma anındaki main HEAD olur).
      * F3-b ✅ tamamlandı (23.12, 10d5998; main'de): docs/BACKTEST.md ön kayıt, sonuç görülmeden sabitlendi;
        koşudan sonra değişiklik yalnız belgenin "Değişiklik kaydı"na tarih ve
        sebeple. Dönem (karar günü): hisse hüküm 2021-01-01..2026-11-20, bilgi
        2012-01-01..2020-12-31; kripto hüküm 2022-03-01..2026-11-20; gümüş
        yalnız bilgi 2012-01-01..2026-11-20. Mum penceresi canlıdaki gibi D'ye
        kadar son 2 yıl. Ana ölçüt: sinyal net − aynı gün eşleşen 1000
        rastgele seçimin ortalaması (tohum befrom-f3-20261223-{i}); ikinci
        ölçüt net − net mevduat. Güven aralığı %95, haftalık ve aylık küme,
        10.000 tekrar (default_rng(20261224)), geniş olanla hüküm. Hüküm:
        yetersiz (< 50) → açıkça kötü (rastgele ya da mevduat üst sınırı < 0)
        → başarılı (ikisinin de alt sınırı > 0 ve ≥10 sonuçlu yılların
        yarısından fazlasında pozitif) → kararsız. Mevduatı hesaplanabilen
        < 50 ise "başarılı" verilemez; testin mevduat çekimi bütün dönemi
        kapsar (canlıdaki 2024 sınırı değil). Duyarlılık: stopaj %0; hissede
        günlük kapanış değişimi %10,5'i aşan pozisyonlar çıkarılınca;
        hükmü değiştiren olursa "kararsız". Yoklama (23.12, koşu #1, commit
        3af714c, manifest.json ile teyit edilecek) belgede; bulgu: XU100 2020
        bölünmesi kırılma olarak görünmüyor (en büyük günlük oran 0,9640,
        2020-07-28), "27.07.2020'yi kesen pozisyonda endeks kıyası yok" kuralı
        düştü. Doğrulanacak: BIST ±%10 fiyat sınırının yürürlük tarihi.
      * F3-c iki commit: (1) yalnız test, tests/test_scan_freeze.py bugünkü
        seçim zincirini eski koddan alınmış sabit değerlerle dondurur (saat
        time_machine olmadan: runner.datetime ve src.data.candles.datetime
        yamalı); (2) taşıma, test dosyası değişmeden geçer. F3-c ✅ tamamlandı
        (23.12; commit 1 fe98431, commit 2 fa12bf4; canlıda):
        src/jobs/selection.py select_day(DayInputs, SelectionPort) +
        signal_values; random_book.pick_random (saf) + place_random (yazma).
        Canlı _scan RepoPort ile çağırır; okuma ve kalite kaydı aynı anda, aynı
        sırada; logger adı src.jobs.runner korundu. Mutasyon kanıtı: sıralama
        ve 10 gün kuralı bozulunca donduran testler kırmızı. Eşit puanda
        sembol sırası yalnız ilk 5 sınırında görünür (allocate sınıf içinde
        yeniden sıralar); test_scan_freeze bunu kapsamıyordu, ayrı
        tests/test_scan_tie_boundary.py eklendi (eski kodla doğrulandı).
      * Savepoint dilimi ✅ dalda tamam (24.12; test/savepoint; testler b382b35
        ve 660b92b, düzeltme 2056d34 ve f7de11b, belge bu commit). MAIN'E
        ALINMADI: F3-f gerçek koşusu bitene kadar main'e yalnız frozen.json
        girer (kod dondurma). Bilinen 1 ve 7 düzeltildi:
        - _remember_issues: kalite yazmaları ve engel okuması tek savepoint'te.
          Yazılamazsa (seçenek A) o gün sinyal yine yok, "sorun bulundu"
          uyarısı yine yazılır, errors'a kalite_kayit.
        - _store_prices: ölçek kontrolü ve upsert tek savepoint'te; düşerse
          fiyat_kayit, varlık ne sinyale ne rastgele havuza girer. Ölçek logu
          savepoint kapanınca.
        - _stocks_are_behind: okunamayan hisse sayıma girmez (stale * 2 >
          okunabilen), errors'a gecikme.
        - try her zaman with begin_nested()'in DIŞINDA (flush ve RELEASE
          hataları da yakalanır). Bağlantı koptu, PendingRollbackError ya da
          oturum is_active false: varlık varlık sürülmez, koşu failed. Zincirde
          selection.DatabaseUnusable (veritabanını tanımaz) ile, asıl hata
          __cause__'da.
        - Erteleme dalı: waiting kaydına yalnız fiyat_kayit ve gecikme;
          varsa koşu partial, healthchecks fail, slot waiting kalır.
        - _evaluate: fiyatı yazılamayan sinyal ve kıyası yazılamayan sınıf o
          koşuda ölçülmez (eski mumla resmi sonuç ya da yanlış kıyas yazılmaz),
          not düşer, sonraki koşuda normal ölçülür.
        Hatasız durumda çağrı, log ve mesaj sırası aynı (test_scan_freeze,
        test_pipeline, test_backtest_live_equivalence değişmedi). Kural parmak
        izi (2dabd5cc...), parametre özeti (0fc02c33...) ve prova paketi
        (ee0c26f0...) düzeltmeden önceyle aynı. Testler: tests/test_scan_isolation.py
        (yerel, Postgres transaction anlamını taklit eden _TxRepo),
        tests/test_db_isolation.py (yalnız CI: tetikleyici, SELECT 1/0,
        pg_terminate_backend). Kırmızı kanıtı: düzeltmesiz CI 660b92b 19 kırmızı.
        Bulgu: b382b35'in CI'ı 35 kırmızı verdi; fazla 18, test_db_isolation'ın
        alembic upgrade'i (env.py fileConfig) src logger'larını kapattığı için
        (aşağıda 15); logger durumu artık saklanıp geri yükleniyor.
      * Savepoint dilimi sonradan main'e alındı (a78db0a).
      * Bölünme dilimi (29.12.2026; test/bolunme; testler a98b7bc, düzeltme 089a371,
        test düzeltmesi 1c4df87, belge c16deff). Main'de (c16deff). Kural:
        hissede |ardışık kapanış değişimi| > %20 (config.STOCK_BREAK_LIMIT, kesin) olan
        EN YENİ kırılma, kırılma mumu dahil son 252 mumun içindeyse
        (config.BREAK_EXCLUSION_BARS = WEEKS_52_BARS) inspect_candles `price_break`
        üretir; varlık puanlanmaz, rastgele havuza (eligible) girmez. Yalnız hisse;
        kripto, gümüş ve %10-20 hisse hareketleri eski 5 seans kuralıyla.
        - Sayım mumla, takvime bakılmaz. Tahmini bitiş yalnız mesajda; takvim
          hesaplayamazsa null, tarama düşmez.
        - Tek kayıt (en yeni kırılma), excluded_until NULL: engeli her tarama yeniden
          üretir; Yahoo kırılmayı düzeltirse engel kendiliğinden kalkar; geri dönüşte
          (revert) veritabanında tarihli engel kalmaz. Kırılma çifti ayrıca
          suspicious_move üretmez.
        - Telegram: ilk gün tam satır ("kapanış %-61,9 değişti (olası bölünme/bedelsiz
          ya da veri hatası); 252 mum boyunca sinyal yok, tahmini bitiş ~GG.AA.YYYY"),
          sonra bütün engelliler için tek kısa satır "Kırılma engeli (olası bölünme):
          ...". Yalnız uyarı; koşuyu partial yapmaz, healthchecks'e fail gitmez.
        - Açık pozisyon uyarısı (runner.break_warnings): gölge/rastgele açık ve
          kırılma > signal_date, ya da gerçek pozisyon ve kırılma > dönem başı; bir kez
          (mark_notice_once), gün sınırı yok. Ölçüm DEĞİŞMEDİ: tutma sırasında
          düzeltilmemiş bölünme hâlâ sahte "gap" çıkışı yazar (test_measure belgeler).
          Okuma hatası olursa errors'a stage kirilma_uyari.
        - Migration yok (issue_type serbest String(32), CHECK yok), Worker değişmedi.
        - Kural parmak izi aynı (2dabd5cc...). Parametre özeti değişti (config'e iki
          sabit): 0fc02c33... → 99c75c61...; LOCK.json ve backtest/results değişmedi.
          Canlı kurallar test edilen kurallardan bu veri filtresi kadar ayrılır (puan,
          eşik, stop, bütçe, ölçüm aynı).
        - Testler: tests/test_price_break.py (20), test_measure'a bilinen sınır testi,
          tests/test_db_isolation.py'de Postgres testi (3 tarama → tek satır). Kırmızı
          kanıtı: a98b7bc CI'da 18 kırmızı. CI Test #82'de tek kırmızı Postgres testinin
          kısıt kontrolüydü (yeni Postgres NOT NULL'ı pg_constraint'te 'n' listeliyor);
          asıl beklentiler (tek satır, excluded_until NULL, kalan_mum 152) o satırdan
          önce koştu ve geçti; kontrol 1c4df87 ile sürümden bağımsız.
        Bulgular (koddan, 29.12):
        - Canlı fiyat: her BIST taramasında Yahoo period="2y", auto_adjust=True
          (stocks.py); upsert_prices son ~500 mumu ezer, first_seen_* korunur. Yahoo
          geçmişi düzeltirse 2 yıl içi tek ölçek olur (detect_change price_rescale
          yazar, scale.py çapası açık sinyalleri düzeltir); 2 yıldan eski satırlar
          güncellenmez, sınırda ölçek karışır. Göstergeler en çok 252 mum kullandığı
          için bugün etkisiz. Yahoo düzeltmezse kırılma kalıcı (dondurmada 2024
          kırılmaları 26.12'de hâlâ düzeltilmemiş).
        - Eski 5 seanslık engelden sonra bozulma (seans): SMA20 13, SMA50 43, SMA200
          ~193 (kesin); RSI ~65-71, MACD ~75-81, ATR ~49-53 (20 tohumlu sentetik ölçüm,
          gerçek seride doğrulanmadı); hacim ort. en çok 13; 52 hafta dibi en çok ~245.
        - Varsayılan ağırlıklarla trend_up yokken en yüksek puan 4 (< 5): aşağı yönlü
          kırılma ~193 seans sahte sinyal üretmez, sinyali bastırır (sentetikte sahte
          sinyal 0, 20 tohumun 14'ünde kaçan sinyal). Yukarı yönlü kırılma sahte
          trend_up açabilir.
        - Açık pozisyonda bölünme: walk "gap" çıkışı, ~-%62 sahte resmi sonuç; giriş
          günü kırılırsa ilk mumda gap (~-2×komisyon). Rastgele havuz da etkilenir
          (ATR şişik, açık rastgele pozisyonda sahte gap). Kıyaslar etkilenmez.
        - Neon (29.12.2026, kullanıcı çalıştırdı): >%20 kırılma 6, 4 hissede (CVKMD,
          FENER ×3, KATMR 14.04.2025 -%28,04, TUKAS). %10-15 arası 42 hareket / 30
          hisse, %15-20 arası 2 hareket. Kırılma yaşamış gölge ya da rastgele pozisyon
          yok; şüpheli altı hissede sinyal ve işlem yok. CVKMD 106. mumda (engelli).
          FENER 252. mumda, sonraki mumla pencereden çıkar.
      * Bilinen, ayrı karar bekliyor (F3-c'de bulundu, DÜZELTİLMEDİ):
        1. ✅ (dalda, savepoint dilimi; main'e F3-f sonrası) ÖNCELİKLİ: veri kalitesi kaydı (_remember_issues →
           add_quality_issue) varlık try bloğunda ama savepoint'siz. Postgres'te
           tek yazma hatası transaction'ı bozar; sonraki bütün varlıklar "puan"
           hatasıyla düşer, tarama tümden bozulabilir. Bellek testleri gösteremez.
        2. Zincirin fiyat okuması (RepoPort.candles) closed_candles'a taramanın
           now'unu vermiyor, gerçek saati okuyor; _store_prices now veriyor. Tarama
           18:10 TR ya da 00:00 UTC'yi geçerken iki saat farklı mum kesebilir.
        3. Rastgele havuzu: varlık puanlanmadan önce havuza giriyor; puanlama
           hata verirse yine rastgele havuzunda kalıyor.
        4. Fiyatı gelmeyen varlık da "taranan" sayılıyor.
        5. scored tür açıklaması 3'lü, kayıt 4'lü (etkisiz; selection.py'de
           tuple olarak taşındı).
        6. İlk 5 kesimi bütçeden önce: ilk 5'ten birine tam adet çıkmazsa 6.
           sıradaki yerine geçmiyor, o gün daha az sinyal çıkıyor (geriye dönük
           testte DaySelection.dropped ile sayılır).
        7. ✅ (dalda, savepoint dilimi; main'e F3-f sonrası) (ek) _store_prices'ın ölçek kontrolü (_note_scale_change) ve BIST
           gecikme kontrolündeki (_stocks_are_behind) fiyat okuması varlık
           bazında yalıtılmamış: tek varlığın okuma hatası bütün taramayı düşürür.
        8. (ek) Rastgele pozisyon stopu yuvarlanmadan saklanıyor (ör.
           36.9032999999999996; ATR float'tan); sinyal stopu 8 haneye
           yuvarlanıyor. Ölçümü etkilemiyor, kayıtta tutarsız.
        9. (F3-d) Canlı gümüş kararı 18:30 TR'de kapanmamış mumla veriliyor:
           SI=F (ve muhtemelen USD/TRY) günlük mumu o saatte açık; closed_candles
           gümüşte de hissenin 18:10 kuralını uyguluyor. Karar yarım mumla,
           ölçüm kesinleşmiş mumla yapılır.
        10. (F3-d) Kripto giriş fiyatı karar anından önce: karar D+1 09:00 TR,
           giriş D+1 mumunun açılışı (00:00 UTC = 03:00 TR, ~6 saat önce). Gölge
           ve testte aynı; gerçek alımda bu fiyat artık alınamaz.
        Savepoint diliminde bulunan aynı riskli yerler (yalnız listelendi,
        DÜZELTİLMEDİ). Postgres'te savepoint'siz bir hata transaction'ı bozar;
        sonraki her çağrı düşer:
        11. Zincirin okumaları (_RepoPort.candles, is_signal_blocked,
           get_weights, has_recent_signal) varlık try'sinde ama savepoint'siz;
           okuma hatası sonraki varlıkları "puan" hatasıyla düşürür. Bu
           okumalarda bağlantı kopması DatabaseUnusable'a çevrilmez: zincir
           sürer, port.holdings()'te düşer (koşu yine failed).
        12. port.holdings() (position_values) varlık try'sinin dışında; _scan
           kuyruğu (place_random → save_paper, scale_warnings →
           mark_notice_once, portfolio_inconsistencies, budget_split notu)
           try'sız: hata bütün koşuyu düşürür.
        13. _evaluate sinyal döngüsü (get_prices, signal_candles →
           set_signal_anchor ve _note_revision → add_quality_issue
           [shadow.py:134], save_result, fill_deposit) sinyal başına try'da ama
           savepoint'siz; sync_shadow ve sync_random'da hiç try yok;
           refresh_deposit (EVDS yazması) ve follow_pending_decisions →
           mark_reminder_sent da korumasız.
        14. _save_signal: try savepoint'in dışında, ama girişteki flush hatası
           SAVEPOINT kurulmadan transaction'ı bozar; hata yakalanır, oturumun
           kullanılır olup olmadığına bakılmaz, tarama sürer ve sonra başka
           yerde (place_random) düşer.
        15. (test) tests/test_views.py'nin alembic upgrade'i (alembic/env.py
           fileConfig, disable_existing_loggers) aynı süreçte src logger'larını
           kapatır. Dosya alfabede sonda olduğu için ardından log kontrol eden
           test yok, sorun görünmüyor; sıra değişirse ya da sonrasına yeni
           test eklenirse caplog testleri boş log görür. test_db_isolation.py
           logger durumunu saklayıp geri yüklüyor; test_views.py'ye
           dokunulmadı. Canlıda ve deploy'da etkisi yok (canlı yalnız
           ScriptDirectory okur, upgrade ayrı süreç).
        16. Yahoo'dan kıyas fiyatı gelmezse ("Fiyat gelmedi") _evaluate eski
           kıyas mumlarıyla ölçer: benchmark_return_pct çıkış günündeki son
           saklı kapanışı alır, resmi sonuç yanlış kıyasla yazılabilir, sonraki
           koşu "Sonuç düzeltildi" gönderir. Savepoint dilimi yalnız fiyat_kayit
           (yazma hatası) için atlar, çekme hatası için değil.
      * F3-a ✅ tamamlandı (23.12, 795893c; canlıda): "Geriye dönük
        test - veri yoklaması (F3-a)" workflow'u (backtest_probe.yml, yalnız
        elle, 30 dk sınır, tahmini 6-10 dk, yalnız EVDS_API_KEY). Getiri,
        sinyal, puan hesaplamaz. Varlık başına ilk/son mum, mum sayısı, eksik
        gün (hisse: TR seans, kripto: takvim, SI=F/USDTRY: hafta içi), tekrar
        eden tarih, geçersiz mum, sıfır hacim, sıçrama (canlı sınırlar), 250.
        mum (ilk karar günü); XU100 27.07.2020 bölünmesi kontrolü; EVDS
        mevduatının 2000'den kapsamı. Yahoo tam geçmiş (period=max, auto_adjust
        canlıdaki gibi), Binance data-api en eskiden sayfalı. Alınamayan varlık
        koşuyu durdurmaz, "alınamadı" yazılır. Çıktı: probe.md, probe.csv,
        manifest.json (artifact, 30 gün) + koşu sayfasında özet. Sonuç dönem
        kararı için okunacak (F3-b).
- [ ] Tüm sinyallerin sonuçlarıyla kural ağırlıkları (kullanıcı kararları
      etkilemez), 50-100 sonuç olmadan değişmez (gerekçe: Temel kurallar)
- [ ] Sonra: kullanıcı tercihlerinden öğrenme
- [ ] İleride: scikit-learn / LightGBM
- [ ] Aday piyasa havası verileri (EVDS): TCMB faiz kararı günleri, yabancı
      yatırımcı haftalık hisse alım-satımı vb. Puanlamaya kural olarak
      eklenmez; 50-100
      sinyal sonucu birikince etkisi ölçülür, anlamlıysa ağırlık/filtre olarak
      değerlendirilir.

## Kural geliştirme (v2)
- [ ] Önce veri temizliği: bölünme dilimi (✅ main'de, c16deff) ve kurumsal işlem kaydı (lot
      düzeltmesi, KAP doğrulamalı oran; gerçek para öncesi zorunlu).
- [ ] Az sayıda, mantığı olan fikir; yüzlerce kombinasyon denenmez:
      * 6-12 aylık göreli güç;
      * endeks düşüş trendindeyken almamak;
      * daha uzun tutma ya da daha geniş stop.
- [ ] Yeni ön kayıt ve önceden yazılmış başarı eşiği (sonuç görülmeden).
- Not: 2012-2020 ve 2021-2026 sonuçları görüldüğü için bu dönemlerde yapılacak bir
  test tam temiz sınav sayılmaz. En temiz sınav bundan sonraki canlı günlerdir.
- [x] Ön kayıt plan onayı (29.12.2026) ve D0a ✅ + D0 ✅ (29.12.2026, 68b213e;
      test/v2-plan, main'e alınmadı). Ön kayıt: docs/BACKTEST_V2.md (tek başına
      yeterli; sonuç görülmeden sabitlendi, getiri hesaplanmadı, deneme koşusu yok).
      * Ön kayıt onaylandı, tanımlar dondu (29.12.2026, 30dd40d). İki
        düzeltme (Değişiklik kaydı): §14 teknik hatalı denemeler belgeye hüküm
        üretildikten sonra topluca yazılır (o zamana kadar kayıt GitHub koşu geçmişi;
        kod dondurma bozulmasın), fixes.json kuralı aynı; §7 sıranın ilerlemesi için
        önceki adayın kırılma payı da ≤ %5.
      * D0a paket yoklaması (yalnız tarih sayıldı, fiyat/getiri okunmadı): v1 paketi
        51931110484 özeti 6afd7489…5a67 tuttu, 115 dosya özeti aynı. XU100 7363 mum
        (1997-07-01..2026-12-22); her karar gününde [D−2 yıl, D) içinde en az 491 mum
        (2020-08-10; hüküm döneminde en az 492, 2021-07-26). K2'nin 200 şartı sağlanıyor.
      * Yalnız hisse (kripto ve gümüş yok). Veri: donmuş v1 paketi, yeni indirme yok.
      * Adaylar: K1 (ana) 12-1 göreli güç, haftanın ilk seansı, en güçlü 5, eşit
        ağırlık, 2×ATR stop, 20 seans; K2 = K1 + XU100 (TL) son kapanış < 200 günlük
        ortalama (yalnız d < D) iken sinyal yok; K3 = K1 seçimi, 60 seans, stopsuz.
      * Dönem: hüküm 2021-01-01..2026-11-20 (K3 ..2026-09-24), tekrar şartı
        2012-2020 (rastgele farkı nokta tahmini > 0). Karar günü 307 / 299 / 470.
      * Bootstrap: K1/K2 hafta, ay, çeyrek; K3 çeyrek, yarıyıl; en geniş aralık.
        Rastgele %95, sabit sıra K1 → K2 → K3; mevduat %98,33 (Bonferroni 3). Aile
        hata payı en çok %5 (kullanıcı kararı), tek aday en çok %2,5. K3'te 12
        yarıyıl: az küme sınırı yalnız not.
      * Hükümler: SINANMADI, KARARSIZ (veri: < 300 sonuç ya da kırılma payı > %5),
        GEÇTİ, KALDI (rastgele üst ucu < +0,5, K3'te +1,5; ya da mevduat üst ucu < 0),
        İZLEMEYE DEĞER (rastgele ve yıl şartları + mevduat nokta tahmini > 0; yalnız
        canlı sessiz izleme hakkı), KARARSIZ. GEÇTİ ve İZLEMEYE DEĞER → 36 ay ve 750
        sonuç sessiz izleme (D7). Gerçek para: yok; Temel kurallar geçerli, canlı karar
        ölçütü D7 planında izleme başlamadan sabitlenir.
      * Bölünme: karar anında canlı %20/252 engeli; tutma süresinde |kapanış
        değişimi| > %20 olan pozisyon sinyalde ve her rastgele tekrarda çıkar.
      * Duyarlılık (veto): stopaj %0, kayma %0,25/yön, %10,5 sıçrama; bilgi:
        kırılmalar dahil.
      * Güç (yalnız v1 kayıtlarından): rastgeleye karşı ~1,0 puan (SE × 1,5 ise ~1,5),
        mevduata karşı %98,33 ile ~4,1 (~6,1) puan / 20 seans gerekir. En olası
        sonuç KARARSIZ ya da İZLEMEYE DEĞER.
      * Ayrı kilit: backtest_v2_run.yml, backtest/v2/{frozen,LOCK}.json, artifact öneki
        backtest-v2-, onay "GERCEK V2 KOSU 51931110484". v1 kilidi, sonuçları ve
        dosyaları değişmez.
      * Dilim sırası: D1 kurallar → D2 motor ve ölçüm → D3 hüküm ve rapor → D4 kilit
        ve workflow → D5 main ve PROVA, v2 dondurma → D6 tek gerçek koşu (en geç
        28.02.2027; v1 artifact süresi dolmuşsa DUR) → D7 (yalnız GEÇTİ ya da
        İZLEMEYE DEĞER) canlı sessiz izleme planı.
- [x] D1 kurallar ✅ (29.12.2026, 6be2ace; test/v2-plan): karar günü, havuz, 12-1 göreli
      güç, XU100 rejimi, K1/K2/K3 seçimi (src/backtest/v2/rules.py); saf fonksiyonlar, yalnız
      sentetik veri. Kural parmak izi 2dabd5cc… değişmedi.
- [x] D2 motor ve ölçüm ✅ (30.12.2026, e8e31c0; test/v2-plan, main'e alınmadı; yalnız
      sentetik veri, gerçek paket açılmadı, getiri hesaplanmadı).
      * src/backtest/v2/engine.py, measure.py, output.py. Kararlar birimlerin karar
        günlerinin birleşimi için bir kez (777 gün); K1, K2, K3 ve hüküm/tekrar ayrı birim.
        Ölçüm canlı measure_horizon (D2 için c = 0,0045 ile ikinci çağrı), D1 mevduatı canlı
        deposit_return_pct, rastgele canlı pick_random + v1 draw_seed; kopya formül yok.
      * Duyarlılıklar tek Variant kuralıyla sinyale ve rastgeleye: ana, D1, D2, D3, B1.
        Düşen (adet/harcama 0), ölçülemeyen ve tutma kırılmasıyla çıkan ayrı sayılır;
        kırılma payı = kırılma / ölçülebilir. Çıktı: birim başına signals.csv (düşenler
        dahil, durum sütunuyla), days.csv, randoms.csv, manifest.json; bütün ya da hiç
        yazılır, bayt bayt deterministik.
      * Okuma kararları (ön kayıtla çelişmez, v1'den farklı): tutma kırılması yuvarlanmamış
        değişimle ve canlı kırılma tanımıyla (quality._change) karşılaştırılır (v1 sıçrama
        duyarlılığı 4 haneye yuvarlıyordu); rastgele stop sinyaldeki gibi 8 haneye
        yuvarlanır ve rastgelede adet 0 düşer (§3.7; v1 rastgelede ikisi de yoktu).
        Mevduat oranları [giriş − 21 gün, çıkış] aralığına dilimlenir (tam listeyle eşit, test).
      * Bulgu: dönem sonu ölçülebilirlikten değil ön kayıttaki 18.12 kuralından gelir;
        2026-11-23 (K1) ve 2026-09-28 (K3) kararları veride ölçülebilir olurdu (çıkış 21.12 /
        22.12) ama birim dışındadır. 2026-11-30 ve 2026-10-05 ufku kesimi aşar, ölçülemez.
      * Testler: elle hesaplanmış örnek; motorun yardımcılarını kullanmayan yavaş ikinci hesapla
        her sinyal ve varyantta tam eşitlik (R_D, rastgele ve mevduat farkı); K3 hep "horizon";
        K2 kapalı haftada sinyal ve rastgele yok; %20 / %20,01 ve %10,5 / %10,51 sınırları
        sinyalde ve rastgelede ayrı; 20. / 60. seans sınırları; ileriye bakma; varlık sırası
        bayt eşitliği; sızıntı (v1 testinin v2 motoruyla tekrarı). Bilinen cevap (K1, tohum
        101, 14 hisse, 26 hafta, 50 tekrar): saf rastgele t = −0,02, +%1 kayma t = 9,99,
        −%1 kayma t = −14,36; düşüş rejiminde K2 sinyali 0.
      * Bozma denemesi (geçici, geri alındı): komisyon, rastgele havuzu, kırılma sınırı,
        rastgelede kırılma dışlaması, rastgelede adet 0, stopaj, K3 ufku, yarım çıktı: 8/8
        yakalandı (adet 0 bozması ilk denemede kaçtı, test sıkılaştırıldı).
      * Süre (sentetik, 100 hisse, 1000 tekrar, yerel tek süreç): karar 0,83 sn/gün, ölçüm ve
        rastgele 0,35 sn/gün → 777 karar günü ≈ 15 dk; GitHub runner'ında ~2 katı bekleniyor
        (doğrulanmadı). Karar günleri bağımsız: gerekirse D4'te paralel koşturulabilir.
      * D2 okuma kararları (kullanıcı kabul etti, 30.12.2026):
        a) Tutma kırılması yuvarlanmadan karşılaştırılır: tam %20 kalır, %20,00001 çıkar.
        b) Rastgele stop da sinyaldeki gibi 8 haneye yuvarlanır; rastgelede adedi 0 olan
           pozisyon düşer (yerine başkası alınmaz).
        c) Mevduat oranlarının [giriş − 21 gün, çıkış] dilimlemesi (hızlandırma) tam listeyle
           aynı sonucu verir; test_rate_window_gives_the_same_deposit_as_the_full_list.
- [x] D3 bootstrap, hüküm, rapor ✅ (30.12.2026, 5af49da, onaylandı; test/v2-plan, main'e alınmadı;
      yalnız sentetik veri, gerçek paket açılmadı, getiri hesaplanmadı).
      * src/backtest/v2/bootstrap_v2.py: §6 kümeli bootstrap (v1 bootstrap.distribution import
        edilir, kopyalanmaz). K1/K2 hafta, ay, çeyrek; K3 çeyrek, yarıyıl. Rastgele %95 (2,5 /
        97,5), mevduat %98,33 (2,5/3 / 100 − 2,5/3). En geniş aralık, eşitlikte tablodaki ilk.
        Her hesap kendi default_rng(20261224) üreteci; 10.000 tekrar.
      * src/backtest/v2/verdict.py: saf (dosya, ağ, saat yok); girdi birim signals.csv
        satırları. SINANMADI, KARARSIZ (veri), GEÇTİ, KALDI, İZLEMEYE DEĞER, KARARSIZ (§9
        sırası); sabit sıra K1 → K2 → K3 (§7). Karşılaştırmalar yuvarlanmamış değerle (aralık
        float, yıl ortalaması tam kesir); verdict.json 6 hane.
      * src/backtest/v2/report.py: Türkçe rapor; hüküm verdict.py'den gelir, yeniden
        hesaplanmaz. Aday başına hüküm, gerekçe, n/n_m, kırılma payı, nokta tahminleri, bütün
        küme aralıkları ve seçilen küme, yıl tablosu, en iyi yıl, 2012-2020, duyarlılıklar,
        şart tabloları; SINANMADI gerekçesi; K3 az küme notu. PROVA başlığı ve dosya yazımı D4.
      * Testler: §9 sınırları (299/300, n_m 299/300, alt uç tam 0, mevduat noktası tam 0, tam e
        ve bir ulp üstü/altı, 29/30 sonuçlu yıl, 4/6 ve 3/6 yıl, tam %60, en iyi yıl çıkınca tam 0,
        kırılma payı tam %5 / 21/401, sıra K1'de ve K2'de), yüzdelik elle (0..12 → 0,1 / 11,9),
        en geniş küme ve eşitlik, yuvarlanmamış karşılaştırma, bağımsız yavaş bootstrap ile
        eşitlik (4 küme × 2 düzey), her hüküm türü için uçtan uca örnek, motor → CSV → hüküm →
        rapor zinciri. Bozma denemesi (geçici, geri alındı): 18/18 yakalandı.
      * D3 okuma kararları (ön kayıtla çelişmez; belge yazmadığı için seçildi):
        1) En iyi yılda eşitlik: eşit en iyi yılların HER BİRİ ayrı ayrı çıkarıldığında kalan
           ortalama > 0 olmalı (kullanıcı onayı, 30.12.2026).
        2) Hüküm aralığı her ölçüt (rastgele, mevduat) ve her varyant için ayrı seçilir.
        3) "En iyi yıl çıkarılınca kalanlar": diğer bütün yılların resmi sonuçları (30'dan az
           sonuçlu, sayılmayan yıllar dahil).
        4) Sayılan yıl resmi sonuç sayısıyla (rastgele farkı olmayanlar dahil); yıllık ortalama
           rastgele farkı olan resmi sonuçlarla.
        5) §9 sırası harfiyen: GEÇTİ'nin bütün şartları sağlanırsa rastgele üst ucu < e olsa da
           hüküm GEÇTİ'dir (KALDI'ya bakılmaz).
        6) Duyarlılıklarda n ≥ 300 şartı yok; yalnız §9'daki aralık ve nokta şartları.
        7) Ölçülebilir 0 iken kırılma payı tanımsız, "aşmıyor" sayılır (n = 0 olduğundan hüküm
           zaten KARARSIZ (veri)).
        8) SINANMADI adayın sayıları ve şart tabloları yine hesaplanır, "keşif" diye yazılır.
- [x] D4 kilit, koşu komutu, workflow ✅ (30.12.2026, 686aafe, CI düzeltmesi 1448949; onaylandı; test/v2-plan, main'e
      alınmadı; yalnız sentetik veri, gerçek paket indirilmedi ve açılmadı, getiri hesaplanmadı,
      workflow koşturulmadı; backtest/v2/frozen.json oluşturulmadı, D5'in işi).
      * src/backtest/v2/lock_v2.py: dondurma kaydı (kayit: v1 backtest/frozen.json'dan 115 dosya
        özeti + paket özeti 6afd…5a67 + belge blob'u + parametre özeti + v2 kural parmak izi; varsa
        üzerine yazmaz) ve tek koşu kilidi (guard, hukum, rapor, raporonly, prova). v1 lock.py'nin
        veri sınıfları ve github.Api import edilir; v1 dosyaları değişmedi.
      * src/backtest/v2/run.py: PROVA (varsayılan) ve GERÇEK; komutlar prova-data, attempt, units,
        verdict, report, fingerprint. Her log satırı kipi yazar ("PROVA · "); hata yalnız aşama,
        sınıf ve konum. Rapor hükmü CSV'lerden yeniden hesaplar, verdict.json bayt bayt aynı değilse
        durur. src/backtest/v2/synth_v2.py: tam sayı aritmetiğiyle sentetik paket (tam: 100 hisse,
        bütün birimler, 1000 tekrar, 10.000 bootstrap; kucuk: 12 hisse, kısa birimler).
      * .github/workflows/backtest_v2_run.yml: yalnız elle, varsayılan PROVA; contents:read +
        actions:read; hiçbir secret yok; concurrency backtest-v2-run (iptal yok); guard 30, hukum
        180, rapor 15 dk. Sıra guard → hukum (yükleme son adım) → rapor. Artifact adları
        backtest-v2-<iş>-a<deneme> (provada prova-v2-, kilide girmez).
      * GERÇEK koşudan önce, paket indirilmeden, sırayla (§14, §2.1): (1) tür gercek; (2) onay
        harfi harfine "GERCEK V2 KOSU 51931110484"; (3) son tarih 28.02.2027 (TR günü); (4)
        backtest/v2/LOCK.json yok; (5) frozen.json var, okunur, biçim, paket özeti, 115 dosya özeti
        v1 kaydıyla aynı; (6) belge blob'u; (7) parametre özeti; (8) kural parmak izi (guard'da
        hesaplanır, hukum guard kaydınınkini alır); (9) çalışma kopyası commit'i = koşu commit'i;
        (10) kod dondurma (frozen.json tek commit'te eklenmiş, ata, sonra yalnız o dosya; kayıtlı
        düzeltmede src/backtest/v2/**, tests/**, fixes.json); (11) GitHub: bu koşu gerçek adlı, süren
        başka koşu yok, hiçbir prova olmayan v2 koşusunda hüküm yok, önceki doğrulanmış denemelerle
        paket/parametre/parmak izi aynı, fixes.json kayıtları tutarlı; hukum'da bu koşunun guard
        kaydı; (12) v1 paketi (koşu 51931110484, backtest-frozen) var ve süresi dolmamış. Sonra
        paket indirilir ve doğrulanır (paket özeti + 115 dosya + evren 100 hisse); deneme kaydı
        yalnız doğrulamadan sonra yüklenir, doğrulamada duran deneme sayılmaz.
      * tests/test_v2_v1_intact.py: v1 dosyaları (src/backtest/*.py, backtest/**, docs/BACKTEST.md,
        backtest_freeze/run/probe.yml; 35 dosya) c16deff blob'larında, docs/BACKTEST_V2.md 30dd40d
        blob'unda; git ls-tree HEAD ile (CRLF kopyaya bakmaz), sığ klonda da sınandı.
      * Testler: onay (boş, küçük harf, baş/son boşluk, yanlış numara, eski v1 metni, Türkçe harf),
        frozen.json yok/bozuk/her özet farklı, hüküm sonrası ikinci koşu ve "Re-run all jobs" RET,
        "Re-run failed jobs" ile rapor izinli, teknik hatadan sonra aynı kodla yeniden koşma izinli
        (özet farklıysa RET), kayıtlı düzeltme izinli, canlı kod/belge/workflow düzeltmesi RET, son
        tarihin günü (23:59 TR) izinli ve ertesi günü (00:00 TR, UTC 21:00) RET, paket yok/süresi
        dolmuş DUR, belirlenemeyen durum RET, prova kilidi kayıt indirmez ve dosya açmaz, PROVA uçtan
        uca iki koşu bayt bayt aynı, her çıktıda PROVA, PROVA gerçek kayda/pakete/kilide hiç dokunmaz
        (dosya açılış denetimi), yarıda düşen koşuda logda sayı ve sembol yok ve çıktı yok, workflow
        yapısı (tetik, varsayılan, izin, secret, eşzamanlılık, süre, sıra, artifact adları).
      * Süre: sentetik tam boyut (100 hisse, 777 karar günü, 6 birim, 1000 tekrar, 10.000
        bootstrap), yerel tek süreç: paket 4,4 sn, doğrulama 2,6 sn, karar 656 sn (0,84 sn/gün),
        ölçüm ve rastgele 535 sn, yazım 3 sn, hüküm 1,5 sn; toplam ~20 dk (son ~5 dk tam test takımıyla
        aynı anda koştu). v2 parmak izi ~13 sn. Runner'da ~2 katı bekleniyor (doğrulanmadı; D5'teki tam
        prova ölçer): hukum ~40-45 dk, sınır 180 dk. Süre rahat: paralelleştirme eklenmedi.
      * Bozma denemesi (geçici, geri alındı): 26/26 yakalandı: onay (boşluk kırpma, büyük/küçük harf), özet
        karşılaştırması (dosya, parametre), kilit (hüküm artifact'ı, LOCK.json, ilk denemeyle parmak izi,
        geniş düzeltme listesi, dondurmadan sonra belge, guard kaydında commit, tek dondurma commit'i),
        varsayılan kip (workflow env, girdi), tarih sınırı (gün dahil değil, UTC günü), paket süresi,
        prova gerçek kaydı okur, prova kilidi kayıt indirir, hata mesajı loga, rapor bayt karşılaştırması,
        gerçek ön kayıt, workflow (secret, eşzamanlılık iptali, push tetiği, geniş izin, provada gerçek
        paket). "Prova gerçek kaydı okur" ilk denemede kaçtı (depoda kayıt yok, açma görünmüyordu); test
        sahte kayıt ve kilit dosyaları varken koşacak şekilde sıkılaştırıldı.
      * CI düzeltmesi (30.12.2026, Test #89: 1 kaldı): test_attempt_refuses_a_pre_record_that_does_not_match
        yerelde geçip CI'da düştü; CI'da GITHUB_RUN_ID dolu olduğu için ön kayıttaki run_id: null önce
        uyuşmadı (run_id), beklenen data_sha256'ya hiç gelinmedi. Kod değişmedi; tests/test_v2_run.py
        modül boyunca GITHUB_RUN_ID, GITHUB_RUN_ATTEMPT, GITHUB_SHA, GITHUB_STEP_SUMMARY'yi boşaltır;
        run_id uyuşmazlığı için ayrı test eklendi. Öteki v2 testleri (lock testleri ortamı kendisi
        veriyor) GITHUB_* doluyken de yeşil. Ders: v2 testleri GITHUB_* doluyken de koşturulur.
      * D4 okuma kararları (belge yazmadığı ya da prompt'la ayrıştığı için seçildi; D4 ile onaylandı):
        1) Son tarih Türkiye günüyle; hesap yapan her deneme (guard ve hukum) için; rapor ve RAPOR
           için değil. 28.02.2027 dahil, 01.03.2027 00:00 TR'den sonra RET ("DUR, karar kullanıcıda").
        2) RAPOR kipi de workflow'a eklendi (prompt yalnız PROVA ve GERÇEK diyordu; belge §14 rapor
           koşusunu istiyor ve dondurmadan sonra workflow değişemez).
        3) frozen.json'a belge blob'u, parametre özeti ve kural parmak izi de yazılır; her gerçek
           denemede ilk denemeyle ve kayıtla karşılaştırılır (belge yalnız ilk denemeyi yazar).
        4) Belge özeti git blob'udur (git hash-object), çalışma kopyasının ham baytları değil.
        5) Kaynak paket koşusu ayrıca doğrulanır: v1 freeze workflow'u, gerçek ad, başarılı, commit
           v1 LOCK.json'daki freeze_commit (53dd989).
        6) "Her yerinde PROVA": log satırları, report.md başlığı, verdict.json, run_manifest.json,
           birim manifest.json'ları ("kip"), KIP.txt, artifact adları ve koşu adı. signals.csv, days.csv
           ve randoms.csv biçimi değişmedi (D2 çıktısı; sütun eklenmedi).
        7) fixes.json'daki her kayıt gerçekten doğrulanmış bir denemeye ait olmalı; kayıtsız düzeltme
           kod dondurmayı açmaz.
        8) RAPOR'da izinli değişiklik: src/backtest/v2/report.py, tests/**, docs/**, ROADMAP.md,
           README.md, backtest/v2/LOCK.json (v1 ile aynı "belgeler" okuması). backtest/v2/results/**
           listede yok: RAPOR gerekirse sonuçlar repoya alınmadan önce yapılır.
      * D5 elle yapılacaklar (sırayla):
        1) D4 ve D4b onayından sonra test/v2-plan CI'da yeşil mi bak (Actions → Test).
        2) main'e ileri sar (merge --ff-only), push; deploy_worker kapısı yeşil mi bak.
        3) Actions → "Kural geliştirme (v2) - koşu" → Run workflow: tur prova, prova_boyut kucuk.
           Üç iş yeşil mi; artifact'lar prova-v2-*; rapor PROVA başlıklı.
        4) Aynısı prova_boyut tam: hukum süresini not et (sınır 180 dk); "PARMAK İZİ"/"kural
           parmak izi" satırını not et.
        5) Provadaki paket sürümleri sabitlenenle aynı mı (D4b): tam provanın prova-v2-hukum-a<n>
           artifact'ındaki run_manifest.json → "packages" requirements-backtest-v2.txt ile birebir aynı
           olmalı (fark olsaydı komutlar DURDU verirdi; yine de gözle bak), "python" 3.12.x'i not et
           (v1 gerçek koşusu 3.12.16). Farklıysa ya da paket eksikse DUR.
        6) v1 paket artifact'ının bitişini kontrol et (§14: Actions → "veri dondur" → 51931110484 →
           Artifacts, ya da API expires_at). Süresi dolmuşsa DUR.
        7) Yerelde temiz main'de: python -m src.backtest.v2.lock_v2 --job kayit (yerel paket sürümleri
           requirements-backtest-v2.txt ile aynı olmalı, değilse RET). Yazdığı parmak izi 4. adımdaki
           runner parmak izine eşit değilse DUR (platform farkı; karar kullanıcıda).
        8) Yalnız backtest/v2/frozen.json'ı commit et (bu dondurma commit'idir; başka dosya içerirse ya da
           birleştirme commit'iyse kilit RET verir), main'e push. Bundan
           sonra koşuya kadar main'e başka push yok.
      * D5 durumu (01.01.2027): adım 1-2 bitti; adım 3 küçük prova (koşu 53172370858, raporu okundu);
        adım 4 tam prova bitti (koşu 53173568914, hukum 19 dk 49 sn, sınır 180 dk; runner parmak izi
        9873fb48… aynı); adım 5 run_manifest.json "packages" requirements-backtest-v2.txt ile
        birebir aynı, Python 3.12.16 (v1 gerçek koşusuyla aynı); adım 6 v1 paketi backtest-frozen
        (51931110484) duruyor. Adım 7-8 ✅: backtest/v2/frozen.json yerelde lock_v2 --job kayit ile
        yazıldı ve tek başına commit edildi (dondurma commit'i d05d7ef, kaynak koşu 51931110484);
        parametre özeti 1679e41d…, parmak izi 9873fb48… (runner ile aynı). D5 bitti.
      * v2 zincir testi (test/v2-zincir, tests/test_v2_chain.py; yalnız tests/** ve ROADMAP.md değişti,
        yalnız sentetik veri; gerçek paket açılmadı, frozen.json oluşturulmadı). Neden: motor
        (test_v2_engine), hüküm (test_v2_verdict) ve rapor (test_v2_report_e2e) ayrı ayrı sınanıyordu;
        bir halkadaki kayma (CSV'de sütunun yanlış varyanta yazılması, hükmün B1'i ana yerine okuması,
        raporun kırılma sayısını yanlış yazması, rastgelede kırılma dışlamasının kapanması) öbür
        halkaların kendi testlerinde görünmeyebilirdi. Tek senaryo (test_v2_engine.synth_case piyasası,
        altı birim, kucuk boyut: 20 tekrar, 500 bootstrap) gerçek komutların yolundan geçer: run.run_units
        (paket okuma yerine sentetik piyasa; motor ve write_result aynı) → diske yazılan signals.csv →
        run.verdict_text (read_units + compute) → verdict.json → run.write_report (CSV'den yeniden hesap,
        bayt eşitliği) → report.md. Beklenenler motordan kopyalanmadı: tests/v2_reference.py'deki yavaş
        hesaptan ve elle; rapor sayıları K1 bölümünün ilgili satırında (sayım satırı, duyarlılık tablosunun
        kendi satırı) arandı. K1_hukum gerçek sayıları:
        a) kırılma 16 / ölçülebilir 65 (pay %24,6; ölçülemeyen 0, resmi sonuç 49): motorda, signals.csv'de
           ve manifest.json'da, hükümde (bellek ve verdict.json) ve raporda aynı.
        b) D3 dahil 42 (ana 49), rastgele farkı nokta tahmini −0,903 (ana +0,605); rapor satırı
           "| D3 … | 42 | -0,903 |".
        c) B1 dahil 65 (ana 49), rastgele farkı +1,343; rapor satırı "| B1 … | 65 | +1,343 |".
        d) rastgele seçimde kırılmayla çıkan pozisyon: 39 resmi sonuçta ana ile B1 rastgele ortalaması
           farklı (ör. 11.03.2024 S02.IS: ana 5,00604575, B1 9,764995; farklar 9,42745425 ve 4,668505);
           signals.csv'deki ortalama ve farklar referansla aynı, o günlerin randoms.csv'sinde %20'yi aşan
           seçilmiş pozisyon var.
        3) kırılma payı %5'i aştığı için K1 KARARSIZ (veri); gerekçede "kırılma payı %5'i aşıyor (16/65)"
           hükümde, verdict.json'da ve raporda.
      * Zincir testi bozma denemesi (geçici, geri alındı; src temiz): 4/4 yakalandı. CSV'de D3 ile ana
        sütunu karıştırıldı (3 test düştü), hükümde B1 ana yerine okundu (1), raporda kırılma sayısı 0
        yazıldı (1), rastgelede kırılma dışlaması kapatıldı (3).
      * Zincir testi sonrası v2 testleri (tests/test_v2_*.py, test_workflow_backtest_v2.py): 530 geçti hem
        GITHUB_* boşken hem doluyken (GITHUB_ACTIONS boş, -p no:time_machine). Yeni testler 5, süre ~3,8 sn (kurulum 2,5 sn). ruff check
        src tests temiz. v1 parmak izi 2dabd5cc… ve v2 parmak izi 9873fb48… değişmedi. Hata bulunmadı;
        v2 kodu değişmedi.
      * D6 elle yapılacaklar (sırayla, en geç 28.02.2027):
        1) Actions → "Kural geliştirme (v2) - koşu" → Run workflow: tur gercek, onay tam olarak
           GERCEK V2 KOSU 51931110484 (başında ve sonunda boşluk yok).
        2) guard RET verirse sebebi oku; teknik değilse DUR. Teknik hata (çökme, zaman aşımı, iptal,
           runner, artifact indirme) → aynı kodla "Re-run failed jobs" ya da yeni koşu; hata satırını
           not et (belgeye hüküm üretildikten sonra topluca yazılır).
           Deneme kaydından ÖNCE düşerse (guard'da "Deneme kaydı" adımı başarıyla bitmedi, hukum atlandı,
           backtest-v2-attempt-a<n> yok): altyapı hatasıysa aynı kodla tekrar. Hata v2 kodundaysa
           (src/backtest/v2/**) yalnız çökmeyi gideren düzeltme yeni commit'le; aynı commit'e
           backtest/v2/fixes.json kaydı {"run_id", "run_attempt", "failed_commit" (düşen denemenin commit'i),
           "reason", "error" (logdaki DÜŞTÜ/DURDU satırı)}; yalnız src/backtest/v2/**, tests/** ve fixes.json
           değişir; frozen.json'a dokunulmaz, belge değişmez. Sonra yeni gerçek koşu; kilit D4c şartlarını
           (a-g) GitHub'dan okuyarak denetler. Hata v1 ya da canlı koddaysa DUR, karar kullanıcıda. Yeni
           dondurma yolu YOK (frozen.json ikinci kez eklenemez).
        3) hukum yeşilse ve rapor düşerse önce "Re-run failed jobs"; rapor kodunda hata varsa yalnız
           report.py düzeltilir ve tur rapor, kaynak_kosu <koşu numarası> ile RAPOR koşusu.
        4) backtest-v2-hukum-a<n> ve backtest-v2-rapor-a<n> artifact'larını indir; report.md,
           verdict.json, run_manifest.json, birim manifest.json ve signals.csv dosyalarını
           backtest/v2/results/<koşu numarası>/ altına, backtest/v2/LOCK.json ile birlikte commit et.
        5) Teknik hatalı denemeleri docs/BACKTEST_V2.md'ye topluca yaz (tarih, koşu, deneme, commit,
           hata).
- [x] D6 tek gerçek koşu ✅ (01.01.2027; test/v2-sonuc dalı, main'e alınmadı). Dondurma d05d7ef
      (backtest/v2/frozen.json; kaynak koşu 51931110484, paket 6afd7489…5a67). Gerçek koşu 53189032663,
      deneme 1, commit d05d7ef; deneme kaydı doğrulandı (parametre özeti 1679e41d…, parmak izi
      9873fb48…, frozen.json ile aynı). Teknik hatalı deneme yok; fixes.json yok; RAPOR koşusu gerekmedi.
      * Hüküm: K1 KARARSIZ (ne açık üstünlük ne açık başarısızlık). K2 ve K3 SINANMADI: sabit sıra
        K1'de kırıldı (K1 rastgele alt ucu > 0 değil); sayıları yalnız keşif.
      * K1 (hüküm dönemi): resmi sonuç n = 1506 (seçim 1526, bütçe/lot düşen 14, kırılma 6, pay %0,4).
        Rastgele farkı +0,369 puan, %95 çeyrek aralığı -1,017 / +1,691 (en geniş, seçildi); mevduat farkı
        +0,999 puan, %98,33 çeyrek aralığı -2,254 / +4,517. GEÇTİ şartlarından 3, 4, 5 sağlandı; 1, 2, 6
        sağlanmadı. KALDI şartı yok (rastgele üst ucu +1,691 ≥ +0,5, mevduat üst ucu > 0). Tekrar dönemi
        (2012-2020) rastgele farkı +0,764 (n = 2344).
      * Sonra: D7 açılmıyor (yalnız GEÇTİ ya da İZLEMEYE DEĞER açar). Varyant denenmez; yeniden sınav
        yalnız yeni ön kayıt ve ileri tarihli veriyle. Gerçek para yok, kurallar değişmez, canlı izleme
        sürer.
      * Sonuç dosyaları backtest/v2/results/53189032663/: report.md (backtest-v2-rapor-a1), verdict.json,
        run_manifest.json, units/<birim>/manifest.json ve signals.csv (altı birim; backtest-v2-hukum-a1).
        Artifact'lardan bayt bayt; days.csv ve randoms.csv alınmadı. backtest/v2/results/.gitattributes
        (`** -text`, v1 ile aynı) satır sonu dönüşümünü kapatır. Kilit backtest/v2/LOCK.json (v1
        backtest/LOCK.json biçimi; kullanıcı kararı 01.01.2027): üç artifact zip'inin sha256'sı, paket,
        parametre özeti, parmak izi, dondurma ve koşu commit'i, hükümler.
      * 5. adım: teknik hatalı deneme olmadığından docs/BACKTEST_V2.md'ye yazılacak kayıt yok; belge
        değişmedi.

- [x] D4b sağlamlaştırma ✅ (30.12.2026, 4f371d0; okuma kararlarının altısı onaylandı; test/v2-plan, main'e alınmadı; yalnız
      sentetik veri, gerçek paket indirilmedi ve açılmadı, getiri hesaplanmadı, workflow koşturulmadı;
      backtest/v2/frozen.json oluşturulmadı). v1 parmak izi 2dabd5cc… ve v2 parmak izi 9873fb48… değişmedi.
      * Sürüm sabitleme: kökte requirements-backtest-v2.txt (pip kısıt dosyası): numpy 2.2.6, pandas 2.3.3,
        pandas-ta 0.4.71b0, holidays 0.110; dolaylı numba 0.61.2, llvmlite 0.44.0, python-dateutil 4.0.0,
        pytz 2026.6, tzdata 2026.6. Linux/CPython 3.12 tekerlekleri var; requirements.txt ile birlikte
        Linux 3.12 için çözüldü (pip --dry-run, 50 paket). backtest_v2_run.yml'nin üç işi
        `pip install -r requirements.txt -c requirements-backtest-v2.txt` ile kurar; başka workflow değişmedi.
        src/backtest/v2/versions.py: v2/run.py'nin bütün komutları ve lock_v2 guard, hukum, kayit hesaptan
        önce kurulu sürümleri karşılaştırır; fark ya da eksik paket → DURDU / RET, bütün kiplerde. Sürümler
        ve Python sürümü run_manifest.json'da ("packages", "python"). Testlerde kurulu sürüm okuyucusu
        sabitlenenlere bağlanır (tests/conftest.py, oturum kapsamı; CI Test işi bu kısıtla kurmaz).
      * v1 gerçek koşusunun kaydında (backtest/results/51935948748/run_manifest.json) paket sürümleri yok;
        yalnız pip_freeze_sha256 (8403dccc…) ve python 3.12.16. Karşılaştırma yapılamadı.
      * Gerçek yolun başarılı hali (tests/test_v2_real_path.py): gerçek biçimli sentetik paket (kip gercek,
        bugünkü evren), sahte BUNDLE_SHA, geçici frozen.json, küçültülmüş "tam" boyut (yalnız monkeypatch);
        attempt --pre → units → verdict → report, workflow'un komutlarıyla. Hiçbir çıktıda ve log satırında
        PROVA yok; rapordaki üç hüküm verdict.json ile aynı; rapor yeniden üretilince bayt bayt aynı.
      * Paket yolu: her gerçek indirme adımı path data, ad backtest-frozen, run-id 51931110484, action
        v1 backtest_run.yml'deki adımla aynı (actions/download-artifact@v7); her --kind gercek veri komutu
        --data data/bundle (4 komut).
      * Kod dondurma gerçek git ile (tests/test_v2_codefreeze_git.py, geçici depo, monkeypatch'siz):
        doğru dondurma kabul; dondurma commit'inde ikinci dosya RET; dondurmadan sonra kod/belge/workflow/
        test/ROADMAP değişirse RET; kayıtlı düzeltme kabul, izin dışı dosyayla RET; ata değilse RET;
        frozen.json iki kez eklenmişse RET; eklenmemişse RET; birleştirme ve kök commit, sığ klon belirlenemez.
        Yeni kontrol (lock_v2.git_commit_files): dondurma commit'i tek ebeveynli ve yalnız frozen.json'ı
        değiştirir (önceden yalnız sonrası denetleniyordu).
      * Düzensiz veri (tests/test_v2_irregular_data.py): penceredeki eksik seans havuzdan çıkarmaz, RS mum
        sayar; ileri mum eksikse çıkış 20. mumda, K3'te 59 mum ölçülemez; penceredeki NaN açılış/yüksek/düşük,
        0 ya da negatif fiyat havuz dışı ("kalite"); NaN hacim hiçbir şeyi değiştirmez; geç başlayan seri
        253 mumda girer, boş pencere çökertmez; erken biten seri havuzdan çıkar, açık pozisyonu ölçülemez
        (stop önce gelirse ölçülür); XU100 eksik günleri yalnız rejim penceresini kısaltır, D mumu yoksa
        rejim aynı, giriş günü yoksa endeks kıyası önceki kapanıştan, çıkış günü yoksa önceki son kapanıştan,
        XU100 D'den sonra hiç yoksa çökme yok. Zaten sınananlar test dosyasının başında adıyla listeli.
      * Bulgu ve kullanıcı kararı (30.12.2026): NaN fiyat canlı koddan çökertiyordu: pencerede NaN kapanış
        (quality._change, `close <= 0` NaN'dan önce) ve tutma süresinde herhangi bir NaN fiyat
        (evaluation.measure.walk). Belge §14 "canlı koddan gelen çökmede DUR". Kullanıcı yükleme kontrolünü
        seçti: v2/run.py load() hisseler ve XU100'de sonlu olmayan açılış/yüksek/düşük/kapanış varsa motor
        çağrılmadan durur (attempt aşamasında, deneme sayılmaz). Canlı ve hesap kodu değişmedi; temiz pakette
        sonuç, parametre özeti ve parmak izi aynı. Gerçek pakette NaN pratikte yok (src/data/stocks.py NaN
        fiyatlı satırı atar, NaN hacmi 0 yazar).
      * D4b okuma kararları (altısı ONAYLANDI, 30.12.2026):
        1) "O commit'ten koşuya kadar yalnız bu dosya değişebilir" dondurma commit'inin kendisini de kapsar.
        2) XU100 çıkış günü mumu yoksa endeks kıyası çıkıştan önceki son kapanışla (§3.4 ölçümü canlı
           measure_horizon'a bırakır; endeks kıyası yalnız bilgi).
        3) Sürüm kontrolü Python sürümünü durdurmaz, yalnız yazar (Python yamalı sürümü sabitlenmedi).
        4) "Ata değil" durumu gerçek akışta git_added_in HEAD geçmişinden okunduğu için oluşamaz (savunma);
           testte başka daldaki commit'le sınandı.
        5) Sonlu fiyat kontrolü yalnız motorun okuduğu serilerde (100 hisse, XU100); hacim denetlenmez.
        6) Bozuk fiyat (boş, NaN, sonsuz açılış/yüksek/düşük/kapanış) donmuş pakette hisse ve XU100 için
           GARANTİLİ yok: v1 dondurması ikisini de probe.fetch_yahoo_max → src/data/stocks.py
           candles_from_ohlcv_frame ile okur ve bu ayrıştırıcı öyle satırı atar (D4c'de
           tests/test_stocks_bad_prices.py ile sınandı). v2 sonlu fiyat kontrolü ikinci emniyet.
        Altısı da ONAYLANDI (kullanıcı, 30.12.2026).
      * Testler: 1081 geçti, 60 atlandı hem GITHUB_* boşken hem doluyken (-p no:time_machine; önceki 991/60).
        Not: GITHUB_ACTIONS=true verilirse test_worker_sql.py veritabanı adresi yok diye bilerek hata verir
        (CI'da Postgres var); dolu koşu GITHUB_RUN_ID, RUN_ATTEMPT, SHA, STEP_SUMMARY, REPOSITORY ile yapıldı.
        ruff check src tests temiz.
      * Bozma denemesi (geçici, geri alındı): 20/20 yakalandı: sürüm karşılaştırması, run.main'de çağrı, kilitte
        iş listesi, kısıt dosyasında sürüm ve eksik paket, manifest'te sürümler, workflow (kısıtsız kurulum,
        indirme klasörü, --data, action sürümü), dondurma commit'inde ikinci dosya, git_commit_files tabanı,
        git_is_ancestor, git_added_in, dondurmadan sonra belge izni, gerçek raporda ve KIP.txt'de PROVA, sonlu
        fiyat kontrolü (çağrı, XU100, açılış). Çağrı ve iş listesi bozmaları kaynak denetiminin yanında
        davranış testlerine de takıldı.
      * GERÇEK koşuda hâlâ ilk kez denenecekler: gerçek paketin indirilmesi ve 115 dosyanın doğrulanması;
        GitHub API'siyle kilit (koşu listesi, artifact'lar, v1 kaynak koşusu, süre); runner'da tam boyut süresi;
        runner'ın gerçek kurulumla (kısıt dosyası) parmak izi ve yerel kayit parmak izi eşitliği; gerçek
        veride motor (yalnız sentetikte sınandı); hüküm ve rapor artifact'larının indirilip birleşmesi.

- [x] D4c kayıttan önce düşen gerçek koşunun düzeltmesi ✅ (30.12.2026, cf4bbcd; onaylandı;
      test/v2-plan, main'e alınmadı; yalnız sentetik veri ve sahte GitHub yanıtı; gerçek paket indirilmedi
      ve açılmadı, getiri hesaplanmadı, workflow koşturulmadı, frozen.json oluşturulmadı). v1 parmak izi
      2dabd5cc… ve v2 parmak izi 9873fb48… değişmedi.
      * Bulgu: guard'da deneme kaydı (attempt.json) yüklenmeden önce v2 kodundaki bir hata koşuyu
        düşürürse kurtarma yolu YOKTU. fixes.json yalnız doğrulanmış deneme kaydına ait kaydı kabul
        ediyordu; yeni dondurma da yoktu (frozen.json ikinci kez eklenemez; var olan dosyayı değiştirmek
        serbest, ama dondurma commit'i ilk ekleme kalır ve sonraki kod/belge değişikliği RET). Belgeye
        değişiklik kaydı eklenince belge blob'u değişir: frozen.json güncellenmezse "belge dondurulandan
        farklı", güncellense de kod dondurma belgeyi izin dışı sayar. Yani hata sabit kalır, aynı kod her
        denemede düşer. lock_v2.check_source'taki "yeni dondurma ancak belgeye değişiklik kaydıyla"
        mesajı var olmayan bir yolu tarif ediyordu; düzeltildi (yol yok, karar kullanıcıda).
      * Karar (kullanıcı, 30.12.2026): C yolu. Yeni dondurma yolu AÇILMAYACAK. Gerekçe: §14 kod hatası
        istisnası yalnız "hiçbir sonuç görülmediyse, yalnız çökmeyi gideren düzeltme" der; doğrulanmış deneme
        kaydı istemez. Kayıt alanları (düşen koşu, deneme, commit, gerekçe, hata satırı) GitHub'dan
        doğrulanabilir. §2.1 "doğrulamada duran koşu deneme sayılmaz" sayımla ilgilidir, düzeltmeyi
        yasaklamaz. Belge değişmedi.
      * Kod (yalnız src/backtest/v2/**): lock_v2.check_unrecorded_fix. fixes.json'daki doğrulanmış denemeye
        ait olmayan kayıt ancak hepsi sağlanırsa kabul: a) koşu ve deneme GitHub'da var, bu workflow'un,
        gerçek (prova ve rapor değil), bitmiş, sonucu failure; b) denemenin commit'i failed_commit;
        c) guard'da "Deneme kaydı" adımı tam bir kez var ve başarıyla bitmemiş, guard dışındaki her iş
        atlanmış ve hiçbir adımı başlamamış; d) koşuda hiç deneme kaydı artifact'ı yok (süresi dolmuş
        ya da geçersiz olan da RET); e) hiçbir koşuda hüküm yok; f) parametre özeti, belge blob'u ve parmak
        izi hem DONDURMA COMMIT'İNDEKİ frozen.json (git show) hem bugünkü frozen.json ile aynı (frozen.json
        dondurmadan sonra değişebildiği için ilk kayda sabitlendi); g) değişen dosyalar mevcut izinde
        (check_code_freeze, değişmedi). Bilgi alınamaz ya da belirsizse RET. Doğrulanmış denemelerin kuralı
        değişmedi. Ek GitHub okuması src/backtest/v2/github_v2.py (deneme ve iş/adım listesi; v1 github.py
        değişmedi; workflow'un actions: read izni yeter).
      * Testler: tests/test_v2_unrecorded_fix.py (80; geçici gerçek git deposu, sahte GitHub JSON'u):
        uçtan uca kabul; arka arkaya iki kez (iki koşu ve aynı koşunun iki denemesi) kabul; önce kayıttan
        önce düşme sonra doğrulanmış denemede çökme (kayıtlıysa kabul, kayıtsızsa ve parametre farklıysa
        RET); a-g her biri tek tek RET; kayıt silinmiş ama hesap işi başlamış RET; API yanıtı eksik
        (502, eksik sayfa, 404, eksik alan) RET; yeni dondurma A (değiştir) ve B (sil-ekle) RET;
        workflow'daki iş ve adım adları kilitle aynı. tests/test_stocks_bad_prices.py (48): ayrıştırıcı
        boş (None, pd.NA), NaN ve sonsuz açılış/yüksek/düşük/kapanışlı satırı atar; NaN hacim satırı
        attırmaz; dondurma kaynağı probe.fetch_yahoo_max hisse ve XU100'de satırı atar (sahte yfinance).
      * Testler: 1209 geçti, 60 atlandı hem GITHUB_* boşken hem doluyken (GITHUB_RUN_ID, RUN_ATTEMPT, SHA,
        REPOSITORY, STEP_SUMMARY; önceki 1081/60). ruff check src tests temiz.
      * Bozma denemesi (geçici, geri alındı, dosya özetleri aynı): kilitte 24/24 yakalandı (a 5, b, c 6, d, e,
        f 4, g, API 4, "yol hep açık"); stocks.py'de 2/2 (sonsuzu kabul etme, satırı atmama).
      * Not: ayrıştırıcıya metin değer ("" gibi) gelirse float() hata verir; yfinance float döndürür, canlı kod
        değişmedi.
      * CI süresi (yalnız rapor; ci.yml değişmedi, hızlandırma yapılmadı): Test 1448949'da 9 dk 53 sn,
        4f371d0'da 17 dk 41 sn. ci.yml'de timeout-minutes YOK (GitHub varsayılanı 360 dk); Test işi pytest'i
        üç kez koşar (bugün, +30 gün, +400 gün). Yerel tek koşu 400 sn: D4b'nin eklediği testler 81,9 sn
        (~%20; yeni dört dosya 57,9 sn, değişen dosyalardaki yeni testler 24,0 sn), D4c'nin yeni testleri
        72,1 sn (test_v2_unrecorded_fix.py; her test gerçek git deposu kurar ve kilidi baştan koşar). En
        yavaşlar: test_v2_real_path uçtan uca (29,7 sn kurulum), test_v2_run prova iki kez (23,6),
        parmak izi kararlılığı (20,0), v1 e2e (17,0); dosya bazında test_v2_run.py 110 sn.

## Kullanıcı notları (30.12.2026), v2'den SONRA
Bu notlar v2 bitmeden ele alınmaz; v2'ye eklenmez.

1. **Tekrar öneri:** takibi süren hisse yeniden önerilebiliyor. Önce bunun kural mı hata
   mı olduğu incelenecek. Fikir: mesajda "zaten takipte: ilk öneri tarihi, giriş, güncel
   durum" yazsın. Tekrar kuralının kendisi ayrı karar ister.
2. **Geç giriş:** eski öneri hâlâ alınır mı? Mevcut plan: test/gec-giris dalı,
   docs/GEC_GIRIS_PLAN.md.
3. **Günlük pozisyon durumu:** açık öneriler her gün değerlendirilip Telegram'a tek özet
   gitsin. Yalnız mevcut kurallarla: TUT / STOP OLDU, ÇIK / SÜRE DOLDU, ÇIK. Yanında
   güncel K/Z, stop'a uzaklık, kalan gün. Alınan ve yalnız izlenen öneriler ayrı
   gösterilsin. Geç giriş işiyle ortak hesap kullanıp kullanamayacağı planda
   değerlendirilsin.
4. **Kâr al ve üstüne ekleme:** yeni kuraldır. Ayrı ön kayıt ve test olmadan öneri olarak
   gösterilmez. v2'ye eklenmez, v2 adaylarının varyantı olarak denenmez.
5. **%25 tek varlık tavanı, GERÇEK PARADAN ÖNCE ZORUNLU:** tavan mevcut pozisyonu düşmüyor
   (src/portfolio/budget.py, src/jobs/selection.py); aynı varlıkta toplam yaklaşık %45'e çıkabilir.
   "Mevcut pozisyon + yeni öneri ≤ %25" testi de yok. Düzeltme ve test gerçek paradan önce.
6. **Çakışan öneriler:** aynı hissenin çakışan önerileri karnede ve Kaçırdıklarım'da çift ağırlıkla
   sayılıyor, uyarı yok. Ek (01.01.2027): tekrar öneriler listede işaretlensin; toplam bir de
   tekrarsız verilsin. Tekrar tanımı (01.01.2027 onaylı): kaçırılan B, aynı varlıkta önceki bir
   KAÇIRILAN A hâlâ takipteyken gelmişse tekrardır. Takipte: A'nın gölgesi var ve çıkışı yok ya da
   B'nin sinyal gününden sonra (`exit_date > signal_date`). Alınmış A'dan sonra gelen B tekrar değildir.
   Takip bittikten sonra gelen yeni öneri de tekrar değildir. Tekrarsız toplam = tekrar olmayanların toplamı.
   - [x] Kaçırdıklarım kısmı ✅ (01.01.2027, bu commit; test/kacirdiklarim-toplam, main'e alınmadı).
     Satırda ", tekrar" yazar; toplamın yanında "tekrarsız: … (n tekrar)" yazar.
   - [ ] Karnedeki çift sayım: AÇIK, ayrı iş.
7. **"Süresi doldu" yazısı:** takibin bittiği sanılıyor, oysa dolan karar süresi. Daha açık yazılsın.

Ek notlar (01.01.2027):

8. **Kaçırdıklarım "Toplam" satırı:** liste son 10 öneriyi gösteriyor, toplam ise hepsini sayıyor
   (01.01.2027: görünenlerin toplamı +245,82 TL, yazan +621,29 TL; fark büyük olasılıkla #1 AHGAZ).
   Toplam kaç öneriyi kapsadığını yazsın; biten ve süren öneriler ayrı gösterilsin.
9. **Toplam bütçeyle yapılamaz:** aynı toplam 13.000 TL bütçeyle elde edilemezdi; girişi olan 9 öneri
   yaklaşık 27.800 TL ister. Satırda gereken para ve "bu toplam bütçeyi aşar" uyarısı yazılsın.
   - [x] Not 8 ve 9 ✅ (01.01.2027, bu commit; test/kacirdiklarim-toplam; main'e alınmaz, v2 gerçek koşusu
     D6 bitene kadar dalda bekler). Yalnız gösterim değişti, ölçüm ve kayıt aynı, migration yok.
     Değişen dosyalar: worker/src/sql.ts MISSED_LIST_SQL, menu.ts, trade.ts. Toplamlar LIMIT'ten önce,
     numeric olarak hesaplanıyor. Ekrana yazılanlar: "Toplam, N öneri (son 10 tanesi listede)", Biten n: …,
     Süren n: … (fiyatsız sayısı), "Girişi bekleyen n: toplama girmez", Hepsi/tekrarsız, "Listede olmayan n öneri: …",
     "Hepsini almak X TL isterdi (n giriş × lot, komisyon dahil); tek bütçeyle yapılamayabilir."
     Gereken para = Σ giriş × lot × (1 + komisyon), yalnız giriş tarafı. Ekranda tam TL'ye yuvarlanır, SQL'de
     kuruşuyla kalır. Nakit ya da bütçeyle karşılaştırılmaz. closed/open dışındaki her durum
     "bekleyen" sayılır, yani sınıflanmayan satır kalmaz. Metin 4096'yı aşarsa liste satırları sondan kısalır,
     özet kalır. Sınama: vitest (menu.test.ts) ve gerçek Postgres
     (tests/test_worker_sql.py::test_missed_list_splits_totals_marks_repeats_and_costs, yalnız CI'da koşar;
     yerelde TEST_DATABASE_URL yok).
10. **Tatil günü taraması:** canlı tarama tatil günlerinde de koşuyor (01.01.2027 18:31'de görüldü);
    geriye dönük test tatilde taramıyor. Tekrar kuralı yüzünden (not 1) ek sinyal çıkabilir; canlı
    ile test arasında fark yaratır. İncelenecek.
11. **healthchecks ping adresleri açığa çıktı:** adresler bir sohbette göründü. 5 check'in ping
    adresi yenilenecek ve HC_PING_* secret'ları (BACKUP, BIST, CRYPTO, EVALUATE, REPORT) birlikte
    değiştirilecek.
12. **Kripto ayrıştırıcısı NaN fiyatı süzmüyor:** src/data/crypto.py:58-59. Hisse ayrıştırıcısı
    (src/data/stocks.py) NaN/sonsuz fiyatlı satırı atıyor, kripto atmıyor.
13. **ruff:** `ruff check .` alembic altında 18 eski hata veriyor (`ruff check src tests` temiz).
14. **Fikir: karnede geçmiş testi satırı** (geriye dönük testin sonucu karnede bir satır olarak).

## Faz 4: Panel
- [ ] Telegram Mini App (Cloudflare, ücretsiz), Streamlit yerine

## Teknik notlar
- Worker tetik anahtarı GitHub'da WORKER_GITHUB_TOKEN (06.03.2027'de dolar);
  deploy bunu Worker'a GITHUB_DISPATCH_TOKEN olarak yükler, değer loga
  yazılmaz. Yenileme: GitHub secret'ını güncelle, deploy_worker işini elle
  çalıştır. 401/403'te Worker günde bir Telegram uyarısı atar.
- Migration'lar geriye uyumlu yazılır (önce ekle, sonra kullan, sonra sil).
  Migration'ı yalnız deploy workflow'u uygular.
- Push akışı (23.12, 7e25a84; 10d5998 ile main'e alındı): ÖNCE
  DALDA TEST, YEŞİLSE MAIN.
  1. İş test/<dilim> dalına push edilir; ci.yml yalnız test/** dallarında (ve
     elle / çağrıyla) koşar: Postgres, normal/+30/+400 gün, ruff, vitest, tsc.
     ci.yml hiçbir secret kullanmaz, veritabanı runner içindeki geçici
     Postgres. Canlıya dokunan workflow'lar (deploy_worker, scan, backup,
     backtest_probe, diagnose_sources) ve geriye dönük test workflow'ları
     (backtest_freeze, backtest_run, backtest_v2_run; yalnız elle) dal push'unda koşmaz; zamanlı işler ve
     Worker tetikleri main'den çalışır (tests/test_workflow_triggers.py).
     Sınır: GitHub dal push'unda da repo secret'larını workflow'lara açar;
     güvence "dal koşusu secret kullanmıyor" kuralı ve testi. Secret'ları
     yalnız main'e açık bir ortama taşımak ücretsiz planda var mı, doğrulanacak.
  2. Yeşilse main ileri sarılır (merge --ff-only; commit kimliği aynı kalır).
  3. deploy_worker main'e HER push'ta koşar (dosya filtresi yok): gate
     (src/ci/gate.py, yalnız GITHUB_TOKEN actions:read) aynı commit için
     ci.yml'nin tamamı (test + worker işleri, son deneme) başarılıysa verify'ı
     atlatır; iptal, yarım, başka workflow ya da pull_request koşusu sayılmaz;
     GitHub'a sorulamazsa tam test koşar. Deploy yalnız (a) gate "zaten test
     edildi" ya da (b) verify başarılı iken başlar; verify başka nedenle
     atlanır, düşer ya da iptal edilirse başlamaz. Sonra alembic upgrade head
     (bekleyen yoksa etkisiz), gölge portföy (sinyal başına upsert), EVDS
     (ON CONFLICT DO UPDATE, silme yok), Worker yayını, setWebhook (aynı adres
     ve secret): hepsi tekrar çalıştırılabilir.
  4. Doğrudan main'e push istisnadır; o durumda verify tam testi koşar.
  5. Geriye dönük test (F3-f): gerçek veri dondurmadan koşu bitene kadar main'e
     backtest/frozen.json commit'i dışında push YAPILMAZ (kod dondurma; koşu
     başka değişiklik görürse durur, docs/BACKTEST.md §13).
  Tahmini kullanım: dilim başına ~7 dk (dal testi ~4, gate ~1, deploy ~2;
  eskiden ~10), ayda ~30 push ile ~210 dk; zamanlı işler ~480 dk; toplam
  ~700 dk/ay (ücretsiz 2.000 dk). Kesin rakam Settings → Billing → Usage.
- Olay (23.12): f, F3-a ve F3-c ile g1-g4 fa12bf4'e kadar main'e push edildi;
  Test kırmızı (test_views.py:592, g3 dönem kuralından önceki eski beklenti:
  aynı giriş/çıkışta mevduat korunur). Deploy verify'da durdu, 0012
  uygulanmadı, Python kodu 0012 beklediği için işler şema kontrolünde atlandı.
  Düzeltme 3af714c yalnız tests/ değiştirdiği için deploy'un dosya filtresine
  takıldı, tetiklenmedi; 0012 elle uygulandı. 21.12'de de (#58/#59) ilk kez
  main'de koşan gerçek Postgres testi kırmızı kaldı. Ders: gerçek Postgres
  testi önce dalda koşar; deploy her main push'unda koşar (yukarıdaki akış).
- Worker SQL sorguları CI'da gerçek Postgres'e PREPARE edilerek test edilir;
  aynı parametre farklı tiplerde kullanılmaz, gerekirse açık cast.
- Alembic head 0012_drop_legacy_views (23.12); Worker EXPECTED_REVISION aynı
  (tests/test_worker_revision.py eşleşmeyi kontrol eder). Deploy önce alembic
  upgrade, sonra Worker; arada Python işleri şema kontrolünde atlar, eski
  Worker "Sistem güncelleniyor" der.
- Mevduat kapsama kuralı (g3, 23.12): girişten çıkışa her takvim günü için o
  gün ya da öncesinde yayınlanmış, o günden en fazla 21 gün eski
  (measure.DEPOSIT_RATE_MAX_AGE_DAYS) bir haftalık gözlem olmalı; bir gün bile
  karşılanmazsa mevduat NULL, rakam uydurulmaz. Yayın gecikmesi: son hafta
  yayınlanmadıysa önceki gözlem taşınır (1-2 hafta gecikme sınırın içinde);
  EVDS 3 haftadan uzun erişilemezse yeni dönemler NULL kalır, oran gelince
  fill_deposit doldurur. evds.carried_rate yaşsız kalır; sınır yalnız mevduat
  hesabında.
- Slot, planlanan andan hesaplanır, çalışmanın başladığı andan değil.
- Testler gerçek saate ve canlı veriye bağlı olamaz; saat parametreyle verilir.
- Testler koşu ortamına (GITHUB_RUN_ID, GITHUB_SHA vb.) bağlı olamaz; v2 testleri yerelde
  GITHUB_* boşken ve sahte değerlerle doluyken iki kez koşturulur (D4, Test #89).
- Arife (21.12 rapor, düzeltme yok): holidays.country_holidays("TR") varsayılan
  olarak yalnız 'public' kategorisini verir; arifeler 'half_day'
  kategorisinde (19.03, 26.05, 28.10.2026; 08.03, 15.05, 28.10.2027). Python
  ve Worker takviminde arife TAM seans günü sayılır. Seans var mı sorusu için
  doğru (mum oluşur; bayatlık, giriş ve süre sayımı bozulmaz). Sınır:
  arifede seans ~13:00'te biter, session_date'in 18:10 kuralı 13:00-18:10
  arasında önceki seansı bekler; tarama 18:30'da olduğu için etkisiz. Yarım
  gün mumunun düşük hacmi volume_spike'ı etkileyebilir; karar bekliyor.
- Worker seans takvimi (worker/src/calendar.ts) 2028 sonuna kadar tatil
  içerir; 2029'dan önce TR_HOLIDAYS ve HOLIDAYS_COVER_UNTIL uzatılır
  (tests/test_worker_calendar.py holidays kütüphanesiyle karşılaştırır).
- Gölge, kaçırılan ve takip getirisinde giriş = sinyal mumundan sonraki
  mumun açılışı (BIST 18:10'da kapanır, sinyal 18:31'de gelir).
- Yahoo BIST günlük mumu akşam anlık fiyattan oluşur, kesinleşmiş hali ertesi gün geç gelir.
- GitHub yedek cron'u 13 saate kadar gecikebilir; geç gelen cron önceki slotu hesaplar.
- GitHub runner'ları ABD'de: konum kısıtlı API'leri Actions'ta test et.
- BtcTurk'te BNB çifti yok; BNB her zaman CoinGecko ile kıyaslanır.
- pandas-ta 0.4.71b0'a sabit (beta); sorun çıkarsa göstergeleri kendi koda taşı.
- Private repo: ayda 2.000 Actions dakikası, kullanımı izle.
- Cloudflare free planda cron tavanı 5; tek */15 cron, yeni işler Worker takvimine.
- Günde bir kez sınırlı uyarılar aynı gündeki yeni hataları gizler;
  şüphede Cloudflare Logs'a bak.
- GitGuardian repoyu izliyor, açık kalsın.
- Worker hataları kullanıcıya E-XXXXXX koduyla gösterilir; Cloudflare Logs'ta bu kodla aranır.
- Test sabitlerinde bağlantı adresleri parçalardan kurulur (GitGuardian); host .invalid.
- Çalışma düzeni: plan → kontrol → onay → dilim dilim commit, her dilimde
  push + CI yeşil. Sormadan geçici workflow veya tek seferlik canlı iş yok.
- İleride (gelir olursa): küçük VPS, KAP/haber analizi için AI API,
  lisanslı anlık BIST verisi.
- BACKUP_PASSPHRASE kaybolursa yedekler açılamaz; parola yöneticisinde ve
  kâğıtta saklanır, sohbete/koda yapıştırılmaz.
- Neon ücretsiz planda geçmiş saklama 6 saat; asıl geri dönüş haftalık yedek.
- EVDS anahtarı: evds3.tcmb.gov.tr → giriş → kullanıcı adı → Profilim → API Key
  Kopyala; GitHub secret EVDS_API_KEY. İstek 'key' HTTP başlığıyla.
  Resmi kılavuz: evds3.tcmb.gov.tr/igmevdsms-dis/documents/showDocument?docId=16
  (EN) ; erişim tanısı: "Kaynak tanı" workflow'u (elle, anahtarsız).
- GitHub secret'ları (15): BACKUP_PASSPHRASE, BUDGET_TRY, CLOUDFLARE_ACCOUNT_ID,
  CLOUDFLARE_API_TOKEN, DATABASE_URL, EVDS_API_KEY, HC_PING_BACKUP,
  HC_PING_BIST, HC_PING_CRYPTO, HC_PING_EVALUATE, HC_PING_REPORT, TELEGRAM_CHAT_ID,
  TELEGRAM_TOKEN, TELEGRAM_WEBHOOK_SECRET, WORKER_GITHUB_TOKEN.
