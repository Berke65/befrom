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
- Mum penceresi: her karar günü D için canlıdaki gibi D'ye kadar olan son
  2 yıllık mumlar (config.HISTORY_PERIOD = "2y"). Tüm geçmiş verilmez, uzun
  ortalamalar canlıdan farklı çıkmasın.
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

Kural bazında başarı gösterilmez.

## 8. Duyarlılık

Hepsi raporlanır. Ana hükümden farklı bir hüküm veren duyarlılık olursa
sınıfın hükmü **"kararsız"** olur. "Yetersiz" hükmü duyarlılıktan etkilenmez.

1. **Stopaj:** ana hesap %17,5; ayrıca %0. Geçmişte oran değişti; %0,
   mevduatı en yüksek gösterdiği için sistemin en aleyhine olan durum.
2. **Veri hatası şüphesi (hisse):** tutma süresinde günlük kapanış
   değişimi %10,5'i aşan pozisyonlar hem sinyalden hem rastgeleden
   çıkarıldığında elde edilen sonuç. Canlı hisse sıçrama sınırı %10
   (config.STOCK_JUMP_LIMIT). %10,5 yuvarlama payı bırakır.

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

## 12. Sonuca göre ne yapılacak

- **Açıkça kötü:** gerçek para yok. Kural değişikliği yeni bir ön kayıt ister
  (yeni belge, yeni dönem ya da canlı veri); bu testin verisiyle ayarlanmaz.
- **Kararsız:** canlı izleme sürer, kural değişmez.
- **Başarılı:** gerçek para için yine 50 canlı resmi sonuç beklenir (Temel
  kurallar).
- **Yetersiz:** hüküm yok, canlı izleme sürer.
- Hiçbir sonuçta parametre ayarı yapılmaz.

## Değişiklik kaydı

- 23.12.2026: ilk sürüm (ön kayıt, koşudan önce).
