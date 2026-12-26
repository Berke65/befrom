# Geriye dönük test: ön kayıt (F3-b)

**Durum:** ön kayıt. Sonuç görülmeden sabitlendi (23.12.2026, test/f3-b dalı).
Bu belgedeki dönem, evren, ölçüt, eşik, tohum ve duyarlılıklar koşudan önce
yazıldı. Koşudan sonra bir şey değişirse belgenin sonundaki "Değişiklik kaydı"
bölümüne tarih ve sebeple eklenir. Eski metin silinmez, üstü çizilir.

**Sonuca bakıp parametre ayarlamak YASAKTIR.** Puan kuralları, ağırlıklar,
eşikler, stop, ufuk, dönem ve evren sonuç görüldükten sonra değiştirilmez.

## 1. Soru

Bugünkü puanlama kuralları geçmişte, komisyon sonrası:
- aynı gün aynı sınıftan rastgele seçimi,
- net mevduatı

yeniyor muydu, yoksa açıkça kötü müydü? Amaç kuralları iyileştirmek DEĞİL;
parametre arama ve ayar yok.

## 2. Tek kod

- Karar zinciri canlıdaki `select_day` (src/jobs/selection.py): veri kalitesi
  (`inspect_candles` ve 5 seanslık engel), 250 mum, göstergeler, puan (eşik 5),
  10 gün tekrar kuralı, sıralama, en fazla 5 sinyal, bütçe ve %25 tavan.
- Ölçüm canlıdaki measure.py: giriş ertesi mumun açılışı, ATR stopu, gap,
  komisyon, kıyas, net mevduat (21 günlük oran yaş sınırı).
- Rastgele seçim canlıdaki `pick_random` / `rank_symbols`
  (src/portfolio/random_book.py).
- Ağırlıklar `DEFAULT_RULE_WEIGHTS`, komisyonlar `DEFAULT_FEE_RATES`
  (hisse %0,2, kripto %0,2, gümüş %1), bütçe 13.000 TL. İkinci formül yazılmaz.
- ~~Mum penceresi: her karar günü D için canlıdaki gibi D'ye kadar olan son
  2 yıllık mumlar (config.HISTORY_PERIOD = "2y"). Tüm geçmiş verilmez, uzun
  ortalamalar canlıdan farklı çıkmasın.~~ (23.12.2026, koşudan önce değişti;
  bkz. Değişiklik kaydı)
- Mum penceresi (canlının başlangıçtaki indirmesi; tüm geçmiş verilmez, uzun
  ortalamalar canlıdan farklı çıkmasın):
  - hisse ve gümüş: D'den 2 takvim yılı önceki günden SONRAKİ mumlar (o gün
    hariç; 29 Şubat → 28 Şubat). Canlı Yahoo indirmesi `period="2y"`
    (config.HISTORY_PERIOD).
  - kripto: D'ye kadar son 500 kapanmış mum. Canlı Binance indirmesi
    `limit = 500` (config.OHLCV_LIMIT); `HISTORY_PERIOD` kriptoda kullanılmıyor.
  - Not: canlı tarama veritabanındaki bütün fiyat geçmişini okur ve geçmiş
    budanmaz; canlı pencere zamanla büyür. Test, başlangıçtaki pencereyi alır.
- Kayıt yuvarlaması canlıdaki gibi (runner `_save_signal`): sinyal fiyatı,
  stopu ve adedi 8 hane, puan 2 hane. Ölçüm kayıtlı (yuvarlanmış) stopla.
- İleriye bakma yok: D kararı yalnız D ve öncesindeki mumlarla verilir.
  Kanıt testi (F3-d): D'den sonraki mumlar değiştirilince D ve öncesindeki
  kararlar (sinyal, stop, adet, rastgele havuz) aynı kalır.
- Kod sürümü: koşunun commit'i ve MEASURE_VERSION (bugün 3) manifest'e yazılır.

## 3. Dönem (karar günü, uçlar dahil)

| Sınıf | Hüküm dönemi | Yalnız bilgi |
|---|---|---|
| Hisse | 2021-01-01 .. 2026-11-20 | 2012-01-01 .. 2020-12-31 |
| Kripto | 2022-03-01 .. 2026-11-20 | yok |
| Gümüş | hüküm verilmez | 2012-01-01 .. 2026-11-20 |

- 250 mumu dolmayan varlık o gün havuza girmez. Canlıda da kontrol havuzdan
  önce yapılıyor (selection.py, `MIN_HISTORY_BARS`).
- Hüküm bütün hüküm dönemiyle verilir. 2026 öncesi/sonrası ayrımı ve bilgi
  dönemi yalnız bilgi amaçlı raporlanır.
- Son karar günü 2026-11-20: hissede 20 seanslık, kriptoda 30 günlük ufuk
  veri indirme gününden önce tamamlanır.
- **Veri kesimi** (24.12.2026, F3-e, koşudan önce eklendi): bütün seriler
  (hisse, XU100, SI=F, USDTRY=X, kripto) ve mevduat **2026-12-22 dahil** kesilir;
  başlangıç tam geçmiş (Yahoo `period="max"`, Binance en eski mum, EVDS
  2000'den). Kesimden sonraki mumlar atılır; indirme günü değişse de kapsam
  aynı kalır. Gerçek dondurma, XU100 ve BTC/TRY'de kesimden en az 2 gün sonraki
  mumu görmeden paket yazmaz (kesim mumları kesinleşmiş olsun). Son karar
  gününün ufku kesim içinde tamamlanmalı: hissede 20. seans 2026-12-18,
  kriptoda 2026-12-20; gram gümüşte 20. mum kesim içinde olmalı, kod bunu
  denetler. Tamamlanmazsa paket yazılmaz. Fazladan mumlar ölçümü değiştirmez (ölçüm
  ufukta durur); testle gösterildi (tests/test_backtest_e2e.py).
- **Tarama anı** (23.12.2026, koşudan önce eklendi):
  - hisse ve gümüş: D günü 18:30 TR (canlı BIST taraması), tek taramada
    birlikte; en fazla 5 sinyal ve bütçe canlıdaki gibi ortak.
  - kripto: D+1 09:00 TR (canlı sabah taraması). Karar günü D = mum tarihi;
    tekrar kuralının "bugün"ü D+1. Akşam taraması aynı mumu görür, canlıda da
    tekrar kuralına takılır; testte ikinci karar yok.
- **Bağımsız koşular** (23.12.2026, koşudan önce eklendi): üç birim, her biri
  boş durumla başlar (tekrar kuralı ve kalite engeli geçmişi yok):
  BIST hüküm (2021-01-01..2026-11-20), BIST bilgi (2012-01-01..2020-12-31),
  kripto hüküm (2022-03-01..2026-11-20). Hüküm sonucu bilgi döneminin
  verisinden etkilenmez. Gümüş iki BIST biriminde de hisseyle birlikte
  taranır, satırları her zaman "bilgi". Bedeli: birim başındaki ilk 10 günde
  önceki sinyallerden gelen tekrar engeli yok.

## 4. Evren

Canlı taramanın taradığı varlıklar: data/assets.csv'de aktif ve kıyas
olmayanlar.
- 100 hisse (assets.csv:2-101), gram gümüş XAG_GRAM (assets.csv:102),
  10 kripto (assets.csv:108-117).
- Endeks, kur ve pasif varlıklar evrene girmez: XU100, USDTRY, SI=F, GC=F,
  XAU_GRAM (assets.csv:103-107). XU100, USDTRY=X ve SI=F yalnız kıyas ve hesap
  girdisi.

## 5. Ana ölçüt

- Sınıf başına ölçülen değer:
  **sinyalin net getirisi − aynı gün eşleşen 1000 rastgele seçimin ortalaması**.
- Resmi ufuk: hisse 20 seans, kripto 30 gün (gümüş 20 seans, bilgi).
  Canlıdaki son ufuklarla aynı (config.STOCK_HORIZONS, CRYPTO_HORIZONS).
- **Rastgele eşleşme:**
  - Her (sınıf, karar günü) için o gün o sınıfta çıkan sinyal sayısı kadar
    varlık seçilir.
  - Havuz canlıdaki gibi: o gün veri kalitesini geçen, 250 mumu dolu,
    göstergeleri hazır bütün varlıklar (sinyal varlıkları dahil).
  - Bütçe, ATR stopu, komisyon ve ölçüm sinyallerle aynı.
  - 1000 tekrar. Tekrar i'nin tohumu `befrom-f3-20261223-{i}`, i = 0..999
    (`rank_symbols` tohum metni).
  - O günün rastgele değeri: her tekrarda seçilen pozisyonların net getiri
    ortalaması; 1000 tekrarın ortalaması. Ölçülemeyen ya da bütçeye sığmayan
    pozisyon o tekrardan düşer. Hiç ölçülebilir pozisyonu olmayan tekrar
    ortalamaya girmez.
- **İkinci ölçüt, mevduat:** sinyalin net getirisi − aynı dönemin net mevduat
  getirisi (measure.py, stopaj %17,5).
- **Ayrıca raporlanır, hükme girmez:** BIST 100 / BTC / Dolar kıyası (canlıdaki
  `BENCHMARK_BY_TYPE`: hisse XU100.IS, kripto BTC/TRY, gümüş USDTRY=X).

## 6. Güven aralığı

- Tarihe göre kümeli bootstrap, %95 (yüzdelik 2,5 ve 97,5), 10.000 tekrar.
  Tohum `numpy.random.default_rng(20261224)`.
- İki kümeleme birlikte hesaplanır: karar gününün ISO haftası ve takvim ayı.
  Her tekrarda kümeler yerine konarak çekilir, ölçütün ortalaması alınır.
- Hüküm her ölçüt için **daha geniş olan aralıkla** verilir.
- Netleştirme (24.12.2026, F3-e, koşudan önce): bir tekrarın değeri çekilen
  kümelerdeki **bütün gözlemlerin ortalamasıdır** (büyük küme daha ağır);
  yüzdelik doğrusal (`numpy.percentile`, `method="linear"`). Hafta = ISO yılı ve
  ISO haftası, ay = takvim yılı ve ayı. Her bootstrap hesabı (sınıf, ölçüt,
  kümeleme, duyarlılık) kendi `default_rng(20261224)` üretecini kurar; sonuç
  hesaplama sırasından bağımsızdır. Platformdan bağımsız sonuç için değerler 10
  ondalık hanede tam sayıya çevrilip toplanır. Hüküm yuvarlanmamış sınırlarla
  verilir; dosyaya 6 haneyle yazılır. Aralıklar eşit genişlikteyse haftalık.
- Tek ortalama hüküm için kullanılmaz. Aynı günlerde çıkan sinyaller bağımsız
  değildir, tutma süreleri üst üste biner.

## 7. Hüküm (sınıf başına; hisse ve kripto)

Sırayla uygulanır:

1. **Yetersiz:** sınıfta hüküm döneminde 50'den az resmi sonuç varsa hüküm
   verilmez.
2. **Açıkça kötü:** rastgele ölçütünün güven aralığının üst sınırı 0'ın
   altında, YA DA mevduat ölçütünün üst sınırı 0'ın altında.
3. **Başarılı:** üçü birden:
   - rastgele ölçütünün alt sınırı 0'ın üstünde;
   - mevduat ölçütünün alt sınırı 0'ın üstünde;
   - sayılan yılların yarısından fazlasında rastgele ölçütü ortalaması
     pozitif. Yıl kararlılığında yalnız en az 10 resmi sonucu olan yıllar
     sayılır. Sayılan yıl yoksa "başarılı" verilemez.
4. **Kararsız:** diğer bütün durumlar.

**Mevduat eksikse:** mevduatı hesaplanabilen sonuç sayısı sınıfta 50'den
azsa mevduat ölçütü "yetersiz" sayılır. O sınıf "başarılı" olamaz, ama
rastgele ölçütüyle "açıkça kötü" hükmü yine verilebilir. Testin mevduat çekimi
canlıdaki 2024 sınırıyla (src/data/evds.py `refresh_deposit` başlangıcı)
DEĞİL, bütün dönemi kapsayacak şekilde yapılır. Yoklamaya göre seri
2007-10-19'dan başlıyor (bölüm 10).

**Gümüş için hüküm verilmez:** tek varlık, rastgele havuzu yok. Yalnız bilgi.

**Gümüşün hisse kesimine etkisi** (23.12.2026, koşudan önce eklendi; bkz. §11
gümüş ileriye bakma): BIST hüküm biriminde gümüşün ilk 5 kesimini değiştirdiği
günler, hisse sinyali çıkan günlerin %5'ini AŞARSA hisse hükmü "kararsız" olur
("yetersiz" ise yetersiz kalır).
- Kesimi değiştirdiği gün: gümüş o gün ilk 5'te (bütçeden önceki sıralamada)
  ve aynı gün, aynı durumla gümüşsüz yapılan karar farklı hisse sinyalleri
  veriyor (sembol, adet, fiyat ya da stop). Karşı-olgu yalnız ölçüm içindir,
  hiçbir şey yazmaz ve sonraki günleri etkilemez.
- Hisse sinyali çıkan gün: BIST hüküm biriminde en az bir hisse sinyali
  kaydedilen karar günü.

Kural bazında başarı gösterilmez.

**Netleştirme** (24.12.2026, F3-e, koşudan önce): resmi sonuç = hüküm
dönemindeki ölçülebilir sinyal. 50 ve yıl başına 10 sayımı resmi sonuçla yapılır
(metin aynen). Rastgele ortalaması olmayan sinyal (o gün ölçülebilir rastgele
tekrar yok) rastgele ölçütünden düşer; düşen sayısı ve rastgele ölçütünün n'i
raporda görünür. Bir yılın "rastgele ölçütü ortalaması" o yılın rastgele
ortalaması olan sinyallerinden hesaplanır; hiç yoksa pozitif sayılmaz. Yıl =
karar gününün yılı. Gümüş payı kesin karşılaştırılır (değişen gün × 100 >
5 × hisse sinyal günü).

## 8. Duyarlılık

Hepsi raporlanır. Ana hükümden farklı bir hüküm veren duyarlılık olursa
sınıfın hükmü **"kararsız"** olur. "Yetersiz" hükmü duyarlılıktan etkilenmez.
Netleştirme (24.12.2026, F3-e, koşudan önce): "yetersiz" ana hükmü kasteder.
Ana hüküm yetersiz değilken bir duyarlılık "yetersiz" verirse (ör. sıçrama
çıkarılınca 50'nin altına düşerse) bu da farklı hükümdür, sınıf "kararsız"
olur. Duyarlılık hükmü aynı sırayla (§7 adım 1-4, mevduat kuralı) ve kalan
sinyallerle verilir; gümüş kuralı ana hükümden sonra uygulanır. Duyarlılık 2
yalnız hissede; kriptoda yok.

1. **Stopaj:** ana hesap %17,5; ayrıca %0. Geçmişte oran değişti; %0,
   mevduatı en yüksek gösterdiği için sistemin en aleyhine olan durum.
2. **Veri hatası şüphesi (hisse):** tutma süresinde günlük kapanış
   değişimi %10,5'i aşan pozisyonlar hem sinyalden hem rastgeleden
   çıkarıldığında elde edilen sonuç. Canlı hisse sıçrama sınırı %10
   (config.STOCK_JUMP_LIMIT). %10,5 yuvarlama payı bırakır.
   Tutma süresi (23.12.2026, koşudan önce netleşti): D kapanışından giriş
   günü kapanışına olan değişim DAHİL, çıkış günü dahil, ardışık kapanışlar
   arası |değişim|. Tam %10,5 kalır, üstü çıkar. Rastgeleden çıkarma her
   tekrarda pozisyon bazında yapılır.
   (24.12.2026, F3-e: kodda doğrulandı, değer mutlak; aşağı yönlü −%11 de
   çıkar. src/backtest/positions.py `_max_close_change`, testi
   tests/test_backtest_engine.py `test_jump_down_is_absolute`.)

## 9. Rapor

Sınıf ve yıl bazında (kural bazında DEĞİL):
- sinyal sayısı; bütçe ya da lot yüzünden düşen sinyal sayısı (`DaySelection.dropped`);
- net getiri medyanı ve ortalaması;
- rastgele kıyası yenme oranı; endeksi yenme oranı (canlı başarı tanımı:
  net > 0 ve net > kıyas); mevduatı yenme oranı;
- en kötü düşüş: tek sinyaldeki en kötü değer ve medyan;
- stop oranı (stop ve gap ile çıkanlar);
- ölçülemeyen sinyal sayısı (ör. kriptoda ufuk günü mumu yok);
- ana ölçütler için haftalık ve aylık güven aralığı ve hükümde kullanılan;
- iki duyarlılığın sonucu.

Çıktı: rapor (markdown), sinyal satırları (CSV), rastgele özeti (CSV) ve
manifest (commit, tohumlar, veri indirme zamanı, dosya özetleri). Canlı
tablolara yazılmaz; workflow'a veritabanı adresi verilmez, sonuçlar artifact
olarak iner.

## 10. Veri yoklaması (F3-a, 23.12.2026)

Koşu "veri yoklaması (F3-a) #1", main dalı; başlangıç 2026-12-23T17:00:42 UTC,
süre 78 sn. Kaynak: commit 3af714c (o sırada origin/main; manifest.json ile
teyit edilecek). Kaynak: kullanıcının koşu sayfasından aktardığı özet.

| Seri | Alınan | İlk mum | İlk karar günü | Not |
|---|---|---|---|---|
| Hisse | 100/100 | en eski 2000-05-10, medyan 2004-02-25, en geç 2025-11-21 | medyan 2005-02-08 | sıçrama içeren 96, geçersiz mum içeren 29 varlık |
| Gümüş (XAG_GRAM) | 1/1 | 2005-01-03 | 2006-01-06 | sıçrama 1, geçersiz mum 1 varlık |
| Kripto | 10/10 | en eski 2019-12-20, medyan 2020-11-20, en geç 2021-06-18 | medyan 2021-07-27 | sıçrama 10, geçersiz mum 0 varlık |
| XU100.IS | - | 1997-07-01 .. 2026-12-23, 7363 mum | - | 52 eksik seans, 28 sıçrama |
| USDTRY=X | - | 2005-01-03 .. 2026-12-23, 5713 mum | - | 20 eksik hafta içi, 6 sıçrama |
| SI=F | - | 2000-08-30 .. 2026-12-23, 6606 mum | - | 260 eksik hafta içi, 45 sıçrama |
| Mevduat (EVDS, 1 aya kadar vadeli TL, haftalık Cuma) | - | 2007-10-19 .. 2026-12-11, 999 gözlem | - | en uzun boşluk 14 gün, 21 günden uzun boşluk 0 |

Alınamayan varlık yok.

**Bulgular:**
- **XU100 2020 bölünmesi kırılma olarak görünmüyor:** pencerede en büyük
  günlük oran 0,9640 (2020-07-28). Yahoo seriyi düzeltmiş. Bu yüzden önceden
  düşünülen "tutma süresi 27.07.2020'yi kesen pozisyonda endeks kıyası yok"
  kuralı DÜŞTÜ. Bilgi döneminde de endeks kıyası olağan şekilde hesaplanır.
- **Mevduat:** bütün dönemleri kapsıyor. 21 günlük yaş sınırını aşan boşluk
  yok; mevduat NULL beklenmez.
- **Kripto:** en geç başlayan varlığın 250. mumu hüküm dönemi başından
  (2022-03-01) önce doluyor (2021-06-18 + 250 gün ≈ 2022-02-23). Hüküm
  döneminde 10 kripto da havuzda olur.
- **Hisse:** en geç başlayan varlık (ilk mum 2025-11-21) 250 mumu dolana kadar
  havuza girmez. Bilgi dönemi başında (2012) havuz 100'den küçüktür.

## 11. Bilinen yanlılıklar ve canlıyla farklar

- **Hayatta kalma yanlılığı:** evren bugünkü liste. Geçmişte batan ya da
  listeden çıkan varlıklar yok. Mutlak getiriyi ve endeks kıyasını iyimser
  yapar. Rastgele seçim aynı evrenden yapıldığı için ana ölçütte iki tarafa
  da büyük ölçüde eşit yansır. Kriptoda daha güçlü: bugünün büyük coinleri
  seçilmiş durumda.
- **Endeks kıyası sistem lehine (kodda doğrulandı):** hisseler ve XU100 aynı
  indirmeyle, `auto_adjust=True` ile alınıyor (src/data/stocks.py `_download`).
  Hisse fiyatları temettü ve bedelsize göre düzeltilmiş, yani toplam getiri
  (src/evaluation/scale.py: "temettü yeniden yatırılmış sayılır"). XU100 fiyat
  endeksi; temettü içermez. Ana ölçüt bu yüzden endeks değil rastgele kıyas.
- **Lot ve bütçe:** düzeltilmiş eski fiyatlar bugünkünden çok düşük. 13.000 TL
  ile lot hesabı gerçekçi değil. Ölçüm yüzde getiriyle; bütçe ya da lot
  yüzünden düşen sinyaller ayrıca sayılır.
- **Testte olmayanlar:** kripto kaynak çapraz kontrolü (ikinci kaynağın
  geçmişi yok) ve %20 yoğunlaşma kuralı (gerçek pozisyon yok).
- **Dolum:** giriş ertesi mumun açılışından, kayma yok. Stop seviyesinden
  (gap'te açılıştan) çıkış; tavan/taban kilidi ve likidite yok sayılır.
- **Kripto:** canlıda günde iki kez taranıyor; testte her kapanmış günlük mum
  için bir karar.
- **Gümüşte istem dışı ileriye bakma** (23.12.2026, koşudan önce eklendi):
  canlı BIST taraması 18:30 TR'de; o saatte gümüş vadeli (SI=F) ve muhtemelen
  USD/TRY günlük mumu henüz kapanmamış, canlı karar yarım mumla verilir.
  Geçmiş veride D mumu kesinleşmiş halde; test gümüş kararında 18:30'da
  bilinmeyen kapanışı kullanır. Gümüş hükümsüz; hisseye etkisi en fazla 5
  sınırı üzerinden, §7'deki %5 kuralıyla sınırlanır ve raporda sayılır.
- **Kripto giriş saati** (23.12.2026, koşudan önce eklendi; kodda doğrulandı):
  karar D+1 09:00 TR'de, giriş fiyatı ise D+1 mumunun açılışı, yani 00:00 UTC
  = 03:00 TR, karardan yaklaşık 6 saat önce (kripto mum tarihi UTC günü,
  src/data/candles.py; giriş ilk ileri mumun açılışı, measure.py `walk`).
  Rastgele kıyasta iki tarafı da aynı şekilde etkiler; mevduat kıyasında
  düzeltmez. Ölçüm değiştirilmedi (canlıdaki gölge ölçümle aynı).
- **Stopaj:** tarih boyunca sabit %17,5 (gerçekte değişti); %0 duyarlılığı
  bölüm 8'de.
- **%10 fiyat sınırı:** BIST günlük ±%10 sınırının yürürlük tarihi
  **doğrulanacak**. Canlı veri kalitesi kontrolü %10'u aşan hisse hareketini
  sıçrama sayıp varlığı 5 seans engelliyor. Sınırın farklı olduğu dönemde
  gerçek hareketler de engellenir; bu, o dönemde sinyal ve havuzu daraltır.
  Yoklamada 96 hissede sıçrama görüldü; bunun ne kadarının veri hatası, ne
  kadarının sınır dışı gerçek hareket olduğu bilinmiyor.
- **Veri tek indirme anından:** Yahoo'nun geriye dönük ölçeklemesi kendi içinde
  tutarlı. Canlı fiyat geçmişiyle karıştırılmaz. İndirme zamanı ve dosya
  özetleri manifest'e yazılır.
- **Kesim kapsamı sabitler, değerleri sabitlemez** (24.12.2026, F3-e, koşudan
  önce eklendi): Yahoo `auto_adjust` sonradan gelen temettü ve bedelsizde eski
  fiyatları yeniden ölçekler; iki farklı günde indirilen paket aynı tarihleri
  ama farklı fiyatları taşıyabilir. Tek güvence donmuş paket (artifact) ve
  repodaki özetleri (backtest/frozen.json).

## 12. Sonuca göre ne yapılacak

- **Açıkça kötü:** gerçek para yok. Kural değişikliği yeni bir ön kayıt ister
  (yeni belge, yeni dönem ya da canlı veri); bu testin verisiyle ayarlanmaz.
- **Kararsız:** canlı izleme sürer, kural değişmez.
- **Başarılı:** gerçek para için yine 50 canlı resmi sonuç beklenir (Temel
  kurallar).
- **Yetersiz:** hüküm yok, canlı izleme sürer.
- Hiçbir sonuçta parametre ayarı yapılmaz.

## 13. Tek koşu kuralı

(23.12.2026, koşudan önce eklendi)
- Gerçek veriyle koşu BİR KEZ yapılır (F3-f), rapor kodu bittikten sonra.
- Yalnız teknik hatada (çökme, zaman aşımı, veri indirme hatası) aynı kod ve
  aynı parametrelerle tekrarlanır. Her deneme (tarih, koşu numarası, commit,
  hata) bu belgeye kayda geçer.
- Sonuç görüldükten sonra yeniden koşulmaz; parametre, tohum, dönem ya da kod
  değiştirilerek tekrar yapılmaz.

(24.12.2026, F3-e, koşudan önce eklendi; uygulama src/backtest/lock.py,
.github/workflows/backtest_freeze.yml ve backtest_run.yml)
- **İki elle workflow:** "veri dondur" gerçek veriyi indirir, keser, kalite
  özeti ve dosya özetleriyle artifact yapar; sinyal ya da getiri hesaplamaz.
  "Koşu" yalnız o donmuş veriyle, ağsız çalışır. İkisinin de varsayılanı PROVA
  (sentetik veri; gerçek veriye erişmez). Gerçek için onay metni: dondurmada
  `GERCEK DONDURMA`, koşuda `GERCEK KOSU <freeze_run_id>`. Koşu adı PROVA,
  GERÇEK ya da RAPOR; adı "PROVA - " ya da "RAPOR - " ile başlamayan (türü
  belirlenemeyen) her koşu gerçek sayılır. Prova koşuları kilide girmez.
- **Donmuş veri:** dondurma koşusunun numarası ve dosya özetleri koşudan önce
  backtest/frozen.json olarak commit edilir. Koşu özetleri bununla karşılaştırır;
  uyuşmazlık ya da eksik veri varsa hesap başlamadan durur. Doğrulamada duran
  koşu deneme sayılmaz. Artifact 90 gün saklanır; doğrulanmış bir denemeden
  sonra süresi dolarsa DUR, otomatik yol yok, karar kullanıcıda.
- **Kod dondurma:** dondurma commit'inden koşuya yalnız backtest/frozen.json
  değişebilir (aşağıdaki kayıtlı istisna hariç); başka dosya değiştiyse koşu
  durur. Gerçek dondurmadan koşu bitene kadar main'e frozen.json commit'i
  dışında push yapılmaz.
- **Hüküm üretilmiş sayılır:** prova olmayan bir koşunun herhangi bir
  denemesinde "hukum" işi başarılı, YA DA o koşuda `backtest-hukum-` ile
  başlayan bir artifact var (iş sonradan düşmüş ya da artifact'ın süresi dolmuş
  olsa da). Bundan sonra hesap yapan gerçek koşu reddedilir. Durum
  belirlenemezse (API hatası, eksik sayfa, okunamayan deneme kaydı) RET.
  Hüküm artifact'ı hukum işinin son adımıdır.
- **Teknik hata:** hüküm artifact'ı yüklenmeden önceki her düşüş (çökme, zaman
  aşımı, iptal, runner hatası, artifact indirme hatası). Hukum düşerse sinyal,
  getiri ya da ara sonuç hiçbir log ya da artifact'a yazılmaz; hata yalnız
  sınıf ve konumla görünür.
- **Her gerçek denemede** veri özeti ve parametre özeti ilk doğrulanmış
  denemeyle aynı olmalı; farklıysa RET (yeni dondurmaya geçilemez).
- **Kod hatası istisnası:** hiçbir sonuç görülmediyse, yalnız çökmeyi gideren
  düzeltme yeni commit'le yapılabilir. Donmuş veri, parametreler, tohumlar ve
  kurallar aynı kalır; gerekçe ve düşen koşunun numarası repoya kaydedilir
  (backtest/fixes.json; koşudan sonra bu bölüme aktarılır). Kilit yeni commit'i
  yalnız bu kayıt varsa kabul eder. Denetim: kayıttaki her düşen koşu API'de
  gerçek, kayıttaki commit'li ve hüküm üretmemiş olmalı; ilk denemenin
  commit'inden bugüne değişen dosyalar yalnız src/backtest/**, tests/** ve
  backtest/fixes.json olabilir (canlı koddan gelen çökmede DUR, karar
  kullanıcıda); veri ve parametre özeti ve sabit sentetik paketle hesaplanan
  kural parmak izi ilk denemeyle aynı olmalı.
- **Hüküm yazıldıktan sonra rapor düşerse:** önce aynı koşuda "Re-run failed
  jobs" (hesap tekrarlanmaz). Rapor kodunda hata varsa RAPOR koşusu: hesap yok,
  kaynak koşunun hükmü CSV'lerden yeniden hesaplanır ve kayıtlı verdict.json
  ile bayt bayt aynı değilse durur. Kaynak koşunun commit'inden bu yana yalnız
  src/backtest/report.py ve tests/** değişebilir; hükümden sonra eklenen sonuç
  dosyaları, backtest/LOCK.json ve belgeler serbest.
- **Bilgi birimi** hükümden sonra, yalnız hukum başarılıysa koşar; teknik
  hatada yalnız aynı koşuda ve aynı commit'le tekrarlanır. Rapor, bilgi
  düşse de hukum başarılıysa çalışır.
- F3-f sonunda report.md, verdict.json, manifest ve signals.csv dosyaları ile
  backtest/LOCK.json repoya commit edilir (artifact 90 günde silinince denetim
  izi kalsın).

## Değişiklik kaydı

- 23.12.2026: ilk sürüm (ön kayıt, koşudan önce).
- 23.12.2026 (F3-d, koşudan önce; hiçbir sonuç görülmedi):
  1. Mum penceresi (§2): kripto için "son 2 yıl" canlıyla çelişiyordu (canlı
     Binance indirmesi 500 mum). Hisse ve gümüş: D'den 2 takvim yılı sonrası;
     kripto: son 500 mum. Kayıt yuvarlaması canlıdaki gibi.
  2. Gümüş (§7, §11): canlı karar 18:30'da kapanmamış mumla; testte ileriye
     bakma bilinen yanlılık. Ek kural: gümüşün ilk 5 kesimini değiştirdiği
     günler hisse sinyali çıkan günlerin %5'ini aşarsa hisse hükmü "kararsız".
  3. Bağımsız koşular (§3): üç birim, boş durumla.
  4. Duyarlılık 2 tutma süresi (§8): D kapanışı → giriş günü kapanışı dahil.
  5. Kripto tarama anı (§3): D+1 09:00 TR, karar günü = mum tarihi.
  6. Kripto giriş saati (§11): giriş karardan ~6 saat önce; bilinen yanlılık,
     ölçüm değişmedi.
  7. Tek koşu kuralı (§13).
- 24.12.2026 (F3-e, koşudan önce; hiçbir sonuç görülmedi, gerçek veri
  indirilmedi):
  1. Veri kesimi (§3): bütün seriler ve mevduat 2026-12-22 dahil, başlangıç tam
     geçmiş (kullanıcı kararı). Gerekçe: indirme günü değişse de kapsam aynı.
  2. Bootstrap (§6): tekrar değeri çekilen kümelerdeki bütün gözlemlerin
     ortalaması, doğrusal yüzdelik (kullanıcı kararı); her hesap kendi
     üretecini aynı tohumla kurar; 10 hane tam sayı toplamı; hüküm
     yuvarlanmamış sınırla.
  3. Duyarlılık (§8): "yetersiz" veren duyarlılık da farklı hükümdür →
     kararsız (kullanıcı kararı; metinle uyumlu okuma).
  4. Resmi sonuç ve sayımlar (§7): 50 ve 10 ölçülebilir sinyalle (metin aynen;
     kullanıcı "rastgele n" önerisinden metin lehine döndü); rastgele
     ortalaması olmayan rastgele ölçütünden düşer, raporda sayılır; yıl =
     karar günü.
  5. Sıçrama ölçüsünün mutlak değer olduğu kodda doğrulandı (§8.2); değişiklik
     yok, yalnız not ve test.
  6. Kesim/ölçekleme yanlılığı (§11).
  7. §13 eklemeleri: iki workflow, prova/gerçek ayrımı, donmuş veri ve 90 gün,
     kod dondurma ve push yasağı, hüküm tespiti, teknik hata tanımı, veri ve
     parametre özeti kuralı, kod hatası istisnası, rapor ve bilgi tekrarı,
     F3-f sonunda repoya alınacak dosyalar.
- 24.12.2026 (F3-e2, gerçek dondurmadan önce; hiçbir gerçek sonuç görülmedi,
  yalnız sentetik prova koşuldu):
  1. §3: gram gümüş için "en geç ~12-21" tahmini kaldırıldı; kural: 20. mum
     kesim içinde olmalı, kod denetler (freeze.horizon_problems). Kod değişmedi.
  2. Rapor biçimi (§9; hesap, hüküm, kilit ve parametreler değişmedi, yalnız
     src/backtest/report.py): PROVA raporunda başlıkta ve özetin üstünde
     "PROVA - sentetik veri, sonuçların anlamı yok"; tür hüküm klasöründeki
     run_manifest.json'dan okunur, belirlenemez ya da koşu türüyle çelişirse
     rapor yazılmaz. "Açıkça kötü" cümlesi ölçütü söyler (rastgele, mevduat ya
     da ikisi). Tablolarda okunur Türkçe adlar (verdict.json aynen). Gümüş
     tablolarında "Rastgeleyi yenme" = "uygulanmaz" (§7: tek varlık, rastgele
     havuzu yok). Sıçrama duyarlılığında çıkarılan sonuç sayısı yazılır.
- 24.12.2026 (F3-f öncesi; gerçek dondurmadan ve gerçek veri görülmeden önce):
  koşu workflow'unda hukum ve bilgi işlerinin süre sınırı 120'den 240 dakikaya
  yükseltildi (guard ve rapor 15 dakika kaldı). Gerekçe: süre tahmini yerel
  sentetik ölçümden büyütüldü, Actions'ta gerçek boyutta ölçülmedi; dondurmadan
  sonra kod dondurma workflow değişikliğine izin vermez. Kural, parametre, tohum
  ve ölçüm değişmedi; parametre özeti ve kural parmak izi aynı.

## Gerçek koşu kaydı (koşudan SONRA eklendi)

(26.12.2026. Yukarıdaki ön kayıt metni değişmedi; bu bölüm sonuç görüldükten
sonra yazıldı ve hiçbir kuralı, eşiği ya da parametreyi değiştirmez.)

**Deneme** (§13 tek koşu kuralı):
- Veri dondurma: koşu 51931110484 (GERÇEK), commit 53dd989
  (53dd9898a099c3ad3c3a904e1a3dc54e0d9c76e1), başlangıç
  2026-12-26T09:55:50 UTC, 91,4 sn. Paket özeti
  6afd7489927b0ff9bb9e66fecb09a8f09b13c6326a24bee1a3704ac196445a67, 115 dosya;
  backtest/frozen.json 3f9df0a ile main'e alındı.
- Gerçek koşu: 51935948748, deneme 1, commit 3f9df0a
  (3f9df0a0f41dc4406b0b2ca0d0696e8d41a367ac). Parametre özeti
  0fc02c3388bf7e8d9ce8d85151cc24ad1497212622244bf88bc68191c60d8bc7, kural
  parmak izi 2dabd5cca86c2bae0de6a15870ab3eff024e0c1f15059a6fba18b1cd65ef0196
  (prova_frozen.json ile aynı). Deneme 1 (yeniden çalıştırma yok); kod hatası
  istisnası kullanılmadı (backtest/fixes.json yok).
- Sonuç dosyaları backtest/results/51935948748/ altında, artifact'lardan bayt
  bayt (report.md, verdict.json, run_manifest.json, attempt.json, üç birimin
  manifest.json ve signals.csv dosyaları; days.csv ve randoms.csv alınmadı).
  Artifact özetleri ve kilit: backtest/LOCK.json. Koşu tekrarlanmaz.

**Hüküm** (§7, §8):
- Hisse: **kararsız.** 1700 resmi sonuç. Rastgele ölçütü ortalama −0,210749,
  aylık aralık −0,782985 / +0,376958; mevduat ölçütü ortalama −0,234092, aylık
  aralık −2,041380 / +1,775370. Yıllar (rastgele ortalaması): 2021 −0,248622,
  2022 +0,944657, 2023 −1,303912, 2024 −0,072812, 2025 −1,400590,
  2026 +0,792943 (6 yılın 2'si pozitif). Duyarlılıklar (stopaj %0, sıçrama
  %10,5; sıçramada 11 sonuç çıktı, kalan 1689) da kararsız.
- Kripto: **kararsız.** 140 resmi sonuç. Rastgele ölçütü ortalama +0,640770,
  aylık aralık −3,420232 / +5,374208; mevduat ölçütü ortalama +2,014384, aylık
  aralık −4,205381 / +10,305692. Stopaj %0 duyarlılığı da kararsız.
- Gümüş: hüküm verilmez. §12 gereği: gerçek para yok, canlı izleme sürer,
  kurallar değişmez.

**Hisse sinyal sıklığı** (bist_hukum signals.csv, 2021-01-01..2026-11-20, 308
ISO haftası): 29 haftada sinyal yok. Ardışık 3 haftalık 306 kayan pencerenin
52'sinde 6 ya da daha az sinyal var (oran 0,1699). Başlangıç yılına göre:
2021 8/52, 2022 11/52, 2023 14/52, 2024 11/52, 2025 3/52, 2026 4/45.

**Canlı ile test arasında §3 ve §11'de yazılı olmayan farklar** (koşudan sonra
kod okunarak bulundu; düzeltilmedi, sinyal sayısını değiştirebilir):
- Elde tutulan pozisyonlar: testte `holdings()` boş (src/backtest/engine.py
  `_Port.holdings`). Canlıda sınıf bütçesinden eldeki piyasa değeri düşülür
  (src/portfolio/budget.py `available_budget`); yer kalmazsa o gün o sınıftan
  sinyal çıkmaz. Canlı bütçe `BUDGET_TRY` secret'ından okunur, değeri burada
  doğrulanmadı (§2'deki 13.000 TL test değeridir).
- Fiyatı gelmeyen semboller: canlıda atlanır (`failed_symbols`,
  src/jobs/selection.py); testte boş küme.
- Geçersiz fiyat (≤0): `inspect_candles` verilen bütün mumları tarar. Canlı
  veritabanındaki bütün geçmişi verir, test 2 yıllık / 500 mumluk pencereyi;
  eski bir bozuk mum canlıda varlığı her gün engeller, testte pencereden
  çıkınca engel kalkar. (Donmuş pakette ≤0 fiyatlı en son mum 2004-08-30;
  hüküm ve bilgi pencerelerine girmiyor.)
- BIST tatil günleri: canlı tarama her hafta içi günü çalışır (scan.yml
  `30 15 * * 1-5`), test yalnız seans günlerinde karar verir. Tatilde canlı
  önceki seans mumunu daha geç bir "bugün"le yeniden tarar; tekrar kuralından
  kurtulan varlık yeni sinyal verebilir.
- Canlıda bayat veri bekleme, düşen ya da atlanan slotlar, şema uyuşmazlığı
  atlaması ve elle başlatılan taramalar; testte yok.
- Kripto CoinGecko yedeği: canlıda hacim bilinmeyince hacim kuralı atlanır ve
  puan düşebilir; testte bundaki kaynak kullanılır.
- §3'teki "akşam taraması canlıda da tekrar kuralına takılır" cümlesi yalnız
  sabah taraması sinyal kaydettiyse doğru; sabah düşer ya da kalite sorununa
  takılırsa akşam taraması sinyal verebilir.

**Bölünmeye benzeyen kırılmalar** (dondurma kontrolünde, sonuç görülmeden
not edildi; ön kayıt gereği veri düzeltilmedi): CCOLA 2024-08-01 −%90,7;
FENER 2024-12-09 −%59,5, 2025-06-23 −%78,6, 2025-12-29 −%63,7; TUKAS
2025-02-03 −%67,4; HEKTS 2024-09-09 −%64,8; EUREN 2024-12-02 −%63,5; CVKMD
2026-08-03 −%61,9 (günlük kapanış değişimi). Bu kırılmalar §8.2 sıçrama
duyarlılığında tutma süresine düşen pozisyonlarla birlikte çıkar; 5 seanslık
engelden sonra 2 yıllık pencerede kalırlar.
