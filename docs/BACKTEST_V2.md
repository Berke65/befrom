# Kural geliştirme (v2): ön kayıt

**Durum:** ön kayıt. Sonuç görülmeden sabitlendi (29.12.2026, test/v2-plan dalı).
Hiçbir v2 adayının getirisi hesaplanmadı, deneme koşusu yapılmadı. Belgedeki
sayısal girdiler yalnız iki kaynaktan gelir: v1 gerçek koşusunun repoda kayıtlı
sonuçları (backtest/results/51935948748/) ve donmuş paketin tarih sayımı (§2.3;
fiyat ve getiri okunmadı).

**Sonuca bakıp tanım değiştirmek YASAKTIR.** Aday tanımları, havuz, dönemler,
tohumlar, kümeler, aralıklar, eşikler, hükümler ve duyarlılıklar koşudan sonra
değişmez. Koşudan önceki her değişiklik belgenin sonundaki "Değişiklik kaydı"na
tarih ve sebeple yazılır; eski metin silinmez, üstü çizilir.

Bu belge tek başına yeterlidir: v1'den alınan her kural burada açıkça yazılıdır.
v1 ön kaydı (docs/BACKTEST.md), v1 kilidi (backtest/LOCK.json) ve v1 sonuçları
değişmez; v1 yeniden koşulmaz.

## 1. Soru

Aşağıdaki üç hisse kuralından (K1, K2, K3) biri geçmişte, komisyon sonrası:
- aynı gün aynı havuzdan yapılan rastgele seçimi VE
- net mevduatı (stopaj sonrası)

geçiyor muydu? "Geçmedi" de geçerli bir sonuçtur. Parametre arama ve ayar yoktur;
üç aday ve sayıları bu belgede sabittir.

Yalnız hisse sınanır. Kripto (v1'de 140 sonuç; yakalanabilir fark çok büyük, §12)
ve gram gümüş (tek varlık, rastgele havuzu yok) v2'ye girmez; ikisinin v1 canlı
izlemesi aynen sürer.

## 2. Veri

### 2.1 Paket

- Yeni veri indirilmez. Kullanılan paket, v1 gerçek dondurma koşusunun paketidir:
  "veri dondur" koşusu **51931110484**, artifact `backtest-frozen`, paket özeti
  (data_manifest.json'un sha256'sı)
  **6afd7489927b0ff9bb9e66fecb09a8f09b13c6326a24bee1a3704ac196445a67**, 115 veri
  dosyası. Dosya özetleri backtest/frozen.json'dadır.
- Kesim: bütün seriler ve mevduat **2026-12-22 dahil**. Seriler Yahoo
  (`auto_adjust=True`, tam geçmiş) ve EVDS kaynaklıdır.
- Koşu, hesaptan önce paket özetini ve 115 dosya özetinin hepsini doğrular;
  uyuşmazlıkta hesap başlamadan durur. Doğrulamada duran koşu deneme sayılmaz.

### 2.2 Evren

- data/assets.csv'de aktif ve kıyas olmayan **100 hisse** (assets.csv satır 2-101).
- XU100.IS yalnız K2'nin rejim filtresi ve bilgi amaçlı endeks kıyası için okunur.
- Mevduat serisi: EVDS 1 aya kadar vadeli TL mevduat, haftalık (paketteki
  deposit.csv).
- Bugünkü evren kullanılır; tarihsel BIST 100 üyeliği kullanılmaz (§13).

### 2.3 XU100 yoklaması (29.12.2026, D0a; yalnız tarih sayıldı)

Paket zip'i yerinde, açılmadan bellekte okundu. Paket özeti 6afd7489…5a67 ile aynı,
frozen.json'daki 115 dosya özetinin hepsi aynı. `series/XU100.IS.csv`: 7363 mum,
1997-07-01 .. 2026-12-22. Her seans günü D için D'den 2 takvim yılı önceki günden
sonraki ve D'den önceki XU100 mumu sayıldı:
- 2012-01-01 .. 2020-12-31: en az **491** (2020-08-10); 2012-01-02'de 503.
- 2021-01-01 .. 2026-11-20: en az **492** (2021-07-26).

K2'nin 200 gözlem şartı bütün karar günlerinde sağlanıyor. Fiyat ve getiri okunmadı.

## 3. Ortak kurallar (üç aday için)

### 3.1 Karar günü ve tarama anı

- **Karar günü D:** her ISO haftasının ilk seans günü. Seans günü canlıdaki
  `src.validation.calendar.is_session_day` ile belirlenir (hafta sonu ve resmi
  tatil seans değil; arife tam seans sayılır). ISO haftası takvim yılından
  bağımsız bütün olarak değerlendirilir.
- **Tarama anı:** D günü 18:30 TR. Yalnız o anda kapanmış mumlar okunur (canlı
  `closed_candles` kuralı: BIST mumu 18:10'da kapanmış sayılır).
- **Mum penceresi:** D'den 2 takvim yılı önceki günden SONRAKİ mumlar, D dahil (o
  gün hariç; 29 Şubat → 28 Şubat). Canlı Yahoo indirmesi `period="2y"`.

### 3.2 Havuz (sinyal ve rastgele için aynı)

Bir hisse D günü havuza girer, ancak hepsi birden sağlanırsa:
1. Canlı `inspect_candles(pencere, asset_type="stock", now=D 18:30 TR)` hiçbir
   sorun döndürmez. Bu kontrol şunları kapsar:
   - Geçersiz fiyat: pencerede herhangi bir mumda açılış, yüksek, düşük ya da
     kapanış ≤ 0 veya sayı değil.
   - Bayat mum: son mum tarihi beklenen seans gününden farklı.
   - Sıçrama: ardışık kapanış değişimi |%10|'u aşan mum varsa, o mumdan sonraki 5
     seans boyunca engel.
   - **Kırılma:** |ardışık kapanış değişimi| %20'yi aşan (config.STOCK_BREAK_LIMIT)
     en yeni kırılma, kırılma mumu dahil son 252 mumun içindeyse
     (config.BREAK_EXCLUSION_BARS) engel.
2. Son mum tarihi = D.
3. Pencerede en az 253 mum (canlı 250 mum kuralı da böylece sağlanır).
4. D mumunda ATR(14) tanımlı. ATR canlı göstergelerdeki gibi pandas-ta `atr`,
   uzunluk 14, pencere mumlarıyla hesaplanır.

### 3.3 Fiyat, stop, bütçe ve lot

- **Sinyal fiyatı:** D kapanışı.
- **Stop (K1, K2):** max(0, D kapanışı − 2 × ATR(14)_D), 8 ondalık haneye
  yuvarlanır. **K3:** stop yok (0).
- **Bütçe:** havuz 13.000 TL; hisse payı %60, yani 7.800 TL. Tek pozisyon tavanı
  havuzun %25'i, yani 3.250 TL.
- **Paylaştırma (sinyal ve rastgele aynı, eşit ağırlık):** seçilen her hisseye
  puan 1 verilir. Canlı `allocate` 7.800 TL'yi eşit paylaştırır; tutar kuruşa aşağı
  yuvarlanır. Adet = ⌊tutar / fiyat⌋.
- Adedi 0 olan seçim **düşer** ve sayılır; yerine sıradaki hisse alınmaz (canlıdaki
  gibi). Rastgelede de aynı.
- Ölçüm yüzde getiriyle yapılır; adet yalnız düşme kuralı için vardır.

### 3.4 Ölçüm (canlı `measure_horizon`, tek tanım)

- **İleri mumlar:** tarihi D'den büyük mumlar.
- **Giriş:** ilk ileri mumun açılışı (D+1 açılışı).
- **Çıkış:** ileri mumlar sırayla, en çok ufuk kadar mum (K1, K2: 20 seans; K3: 60
  seans) yürünür. Her mumda sırasıyla:
  1. açılış < stop ise çıkış açılıştan ("gap");
  2. değilse en düşük ≤ stop ise çıkış stop fiyatından ("stop");
  3. değilse ve bu ufkun son mumuysa çıkış kapanıştan ("horizon").
- Ufuk dolmadan mumlar biterse (stop ya da gap da yoksa) pozisyon ölçülemez.
- K3'te stop 0 olduğu için çıkış yalnız "horizon" olur.
- **Net getiri (%):** (çıkış × (1 − c)) / (giriş × (1 + c)) − 1, × 100. c = tek yön
  komisyon, hisse **%0,2** (0,002); girişte ve çıkışta. 4 ondalık hane.
- **Net mevduat (%):** girişten çıkışa (giriş günü dahil, çıkış günü hariç) her
  takvim günü için:
  - O gün ya da öncesinde yayımlanmış en yeni haftalık brüt oran r alınır. Bu oran
    o günden 21 günden eskiyse mevduat hesaplanamaz.
  - Günlük çarpan f = (1 + r × (1 − s) / 100)^(1/365) − 1, s = stopaj **%17,5**.
  - Mevduat = (Π(1 + f) − 1) × 100.
- **Endeks kıyası (yalnız bilgi):** XU100'ün giriş günü açılışından (yoksa önceki
  kapanış) çıkış günü kapanışına komisyonsuz getirisi.

### 3.5 Tutma süresinde kırılma

- Pozisyonun **en büyük günlük kapanış değişimi:** D kapanışından çıkış günü
  kapanışına kadar (D → giriş günü kapanışı dahil) ardışık kapanışlar arası
  |değişim| × 100'ün en büyüğü.
- Bu değer **%20'yi aşan** pozisyon ana hesaptan çıkar (tam %20 kalır):
  - sinyalde pozisyon düşer;
  - rastgelede her tekrarda, pozisyon bazında düşer.
- Gerekçe: günlük ±%10 fiyat sınırı varken %20'yi aşan günlük değişim gerçek
  hareket olamaz; düzeltilmemiş bölünme/bedelsiz ya da veri hatasıdır (sınırın
  geçmişteki yürürlüğü doğrulanmadı, §16.2).
- **Kırılma payı** = tutma kırılması yüzünden çıkan sinyal / ölçülebilir sinyal.
  Raporlanır.

### 3.6 Resmi sonuç

Resmi sonuç = hüküm dönemindeki, ölçülebilir ve tutma süresinde kırılma yüzünden
çıkmamış sinyal.

### 3.7 Rastgele kıyas

- Her karar günü D için o gün kaydedilen (adedi > 0) sinyal sayısı kadar hisse,
  **aynı havuzdan** (sinyal hisseleri dahil) seçilir.
- 1000 tekrar, i = 0..999. Tekrar i'nin tohum metni `befrom-v2-20261229-{i}`.
- Sıralama canlı `rank_symbols`: her sembol için
  sha256("{tohum}|{D}|stock|{sembol}") baytlarına göre artan sıra; ilk k sembol
  alınır.
- Paylaştırma, adet, düşme, stop, ufuk, ölçüm ve tutma kırılması dışlaması
  sinyallerle aynıdır (K3'ün rastgelesi de 60 seans, stopsuz).
- Bir tekrarın değeri: o tekrarda ölçülebilir ve dışlanmamış pozisyonların net
  getiri ortalaması. Hiç pozisyonu kalmayan tekrar ortalamaya girmez.
- O günün rastgele değeri R_D: kalan tekrarların ortalaması. Hiç tekrar kalmazsa o
  günün sinyalleri rastgele ölçütünden düşer (sayı raporlanır).

### 3.8 Ölçütler (sinyal başına, yüzde puanı)

- **Rastgele farkı** = sinyalin net getirisi − R_D.
- **Mevduat farkı** = sinyalin net getirisi − aynı giriş-çıkışın net mevduatı.
  Mevduatı hesaplanamayan sinyal bu ölçütten düşer.

## 4. Adaylar

### K1 (ana aday): 12-1 göreli güç, haftalık, en güçlü 5

- t = D mumunun penceredeki sırası, close[t − n] = D'den n mum önceki kapanış.
- **RS** = close[t − 21] / close[t − 252] − 1 (12 aylık getiri, son 1 ay atlanır).
  Ondalık (Decimal) hesaplanır, yuvarlanmaz. 21 ve 252, ay ve yılın seans
  karşılığıdır.
- **Seçim:** havuzdaki hisseler RS'ye göre büyükten küçüğe, eşitlikte sembol alfabe
  sırasıyla dizilir; **ilk 5** seçilir. 5, canlıdaki en fazla 5 sinyal kuralıdır
  (config.MAX_SIGNAL_COUNT).
- **Tekrar kuralı yok:** her haftalık kuşak bağımsız bir pozisyondur; aynı hisse art
  arda haftalarda yeniden seçilebilir ve açık pozisyonu varken de seçilir.
- **Giriş ve çıkış:** §3.4; stop 2 × ATR, ufuk 20 seans.
- **Gerekçe:** 3-12 aylık kesitsel momentum ve son ayın atlanması akademik
  literatürün standart tanımıdır (§16.1). Haftalık karar ve 20 seans tutma, üst
  üste binen kuşak portföyüdür (aynı anda ~4 kuşak). Çıkış v1 ile aynı tutulur;
  böylece v1'e göre değişen yalnız seçimdir.

### K2: K1 + endeks rejim filtresi (TL)

- XU100.IS kapanışları, D'nin penceresinden (§3.1) ve **yalnız tarihi D'den küçük**
  mumlardan alınır.
- L = bu mumların en yenisinin kapanışı. O = son 200 mumun kapanış ortalaması (L
  dahil).
- **L < O ise rejim düşüştür:** o hafta K2 sinyal vermez. L ≥ O ise K2'nin
  sinyalleri K1'in sinyalleriyle aynıdır.
- 200 mum yoksa K2 o hafta sinyal vermez (§2.3: bu durum paket içinde hiçbir karar
  gününde oluşmuyor).
- D günü yerine D'den önceki mum kullanılır, çünkü canlıda XU100 günlük mumu 18:30'da
  kesinleşmemiş olabilir.
- **Gerekçe:** 200 günlük ortalama, 10 aylık ortalama zamanlama kuralının günlük
  karşılığıdır. Düşüş piyasası sonrasında momentum kazancının kaybolduğu literatürde
  vardır (§16.1).
- **Sınır:** filtre bu dönemde seyrek devreye girebilir; o durumda K2 pratikte K1'e
  eşit olur ve ek bilgi vermez. Filtrenin kapattığı hafta sayısı raporlanır; bu
  sayıdan sonuç çıkarılmaz.
- Rastgele kıyas aynı günlere eşleştiği için K2 rastgele ölçütünü kendi başına
  iyileştiremez; beklenen etkisi mevduat ölçütündedir.

### K3: K1 seçimi, 60 seans tutma, stop yok

- Seçim K1 ile aynı. Stop 0, ufuk **60 seans**; çıkış yalnız 60. ileri mumun
  kapanışından. Rastgelesi de 60 seans ve stopsuz.
- **Gerekçe:** literatürdeki momentum portföyleri stopsuz ve aylarca tutulur (3 ay
  tutma örnekleri var, §16.1). v1'de hisse çıkışlarının %46'sı stop ya da gap
  (787/1700; v1 signals.csv, kayıtlı).
- K3'ün hüküm dönemi ufuk kesimi yüzünden kısadır (§5).

**Dördüncü aday yok, bilerek.** "v1 kuralları + filtre" türü bir aday v1
sinyallerinin alt kümesi olurdu; o sinyallerin getirileri v1 signals.csv'de
görüldü.

## 5. Dönemler ve birimler

| Birim | Dönem (karar günü, uçlar dahil) | Karar günü | Rolü |
|---|---|---|---|
| Hüküm, K1 ve K2 | 2021-01-01 .. 2026-11-20 | 307 (ilk 2021-01-04, son 2026-11-16) | Hüküm |
| Hüküm, K3 | 2021-01-01 .. 2026-09-24 | 299 (son 2026-09-21) | Hüküm |
| Tekrar, K1, K2 ve K3 | 2012-01-01 .. 2020-12-31 | 470 (ilk 2012-01-02, son 2020-12-28) | Tekrar şartı (§9 GEÇTİ 5) |

- Son günlerin gerekçesi: 2026-11-20'den sonraki 20. seans 2026-12-18'dir; 2026-09-24'ten
  sonraki 60. seans 2026-12-18'dir. 2026-12-18 kesimin (2026-12-22) içinde ve kesimden
  önce kesinleşmiş son günlerdir (v1 ile aynı sınır).
- Gün sayıları seans takviminden hesaplandı. Ölçüm paketteki gerçek mumlarla yapılır;
  ufku dolmayan pozisyon ölçülemez sayılır.
- Gerçek veride geliştirme yoktur. Geliştirme ve doğrulama yalnız sentetik veride
  yapılır. Tek gerçek koşu, iki dönemi birlikte üretir.
- Her iki dönemin de v2 getirileri görülmedi. Ancak dönemlerin makro geçmişi
  biliniyor; hiçbiri tam temiz sınav değildir. Temiz sınav canlı sessiz izlemedir (§10).

## 6. Güven aralığı (kümeli bootstrap)

- **Değerler:** ölçütün sinyal başına değerleri (yüzde puanı), 10 ondalık hanede tam
  sayıya çevrilir (yarım çifte yuvarlama). Toplamlar tam sayıyla yapılır.
- **Kümeler:** karar gününden türetilir.

  | Aday | Kümeler |
  |---|---|
  | K1, K2 | ISO haftası (ISO yılı, hafta), takvim ayı (yıl, ay), takvim çeyreği (yıl, ⌈ay/3⌉) |
  | K3 | Takvim çeyreği, takvim yarıyılı (yıl, ay ≤ 6 ise 1, değilse 2) |

- **Tekrar:** küme sayısı G kadar küme, yerine koyarak eşit olasılıkla çekilir. Tekrar
  değeri = çekilen kümelerdeki bütün gözlemlerin ortalaması (büyük küme daha ağır).
  **10.000 tekrar.**
- **Üreteç:** her hesap (aday, ölçüt, kümeleme, duyarlılık, aralık) kendi
  `numpy.random.default_rng(20261224)` üretecini kurar; sonuç hesaplama sırasından
  bağımsızdır.
- **Yüzdelik:** doğrusal (`numpy.percentile`, `method="linear"`).
  - %95 aralık: 2,5 ve 97,5.
  - %98,33 aralık: 2,5/3 ve 100 − 2,5/3 (0,8333… ve 99,1666…).
- **Hüküm aralığı:** adayın kümelerinden **en geniş** aralık (üst − alt). Eşit
  genişlikte, tablodaki sırada ilk küme.
- Hüküm yuvarlanmamış sınırlarla verilir; dosyaya 6 haneyle yazılır.
- **Not:** haftalık küme K1/K2'nin 20 seanslık tutmasından kısadır. En geniş aralık
  alındığı için yalnız aralığı genişletebilir, daraltamaz; tek başına geçerli küme
  sayılmaz. Asıl güvence çeyrektir.
- **Küme sayısı ve sınırı** (seans takvimiyle sayıldı):
  - K1/K2 hüküm: 307 hafta, 71 ay, 24 çeyrek.
  - K3 hüküm: 23 çeyrek, **12 yarıyıl**.
  - Az kümeli yüzdelik bootstrap aralığı dar çıkarma eğilimindedir. 12 kümede
    %98,33'ün kuyruğu birkaç uç yarıyıla bağlıdır.
  - v1 kayıtlarında bunun izi var: v1 hisse rastgele farkında yarıyıl SE'si 0,303,
    çeyrek SE'si 0,334.
  - K3 hükmü bu yüzden en zayıf hükümdür; raporda bu sınır yazılır. Ek kural yoktur.

## 7. Çoklu aday ve hata payı

- **Rastgele ölçütü, sabit sıra K1 → K2 → K3, her biri %95 aralıkla.**
  - ~~K2'nin rastgele ölçütü yalnız K1 en az 300 resmi sonuca sahipse ve K1'in rastgele
    alt sınırı > 0 ise sınanır.~~ (29.12.2026, koşudan önce değişti; bkz. Değişiklik
    kaydı)
  - K2'nin rastgele ölçütü yalnız üçü birden sağlanırsa sınanır: K1 en az 300 resmi
    sonuca sahip, K1'in kırılma payı ≤ %5 (§3.5) ve K1'in rastgele alt sınırı > 0.
  - K3 için aynı şart K2'den aranır.
  - Sıra kırılınca kalan adaylar SINANMADI olur.
  - Sıra yalnız ana hesapla (duyarlılıksız) ilerler; mevduat sırayı etkilemez.
- **Mevduat ölçütü:** her aday için **%98,33** aralık (Bonferroni, 3 aday).
- **Hata payı hesabı:**
  - "%95 aralığın alt ucu > 0" kuralı tek yönlü %2,5 düzeyinde bir testtir.
  - Rastgele ailesi: sabit sıra, her adımda %2,5 harcar ve önceki adım
    reddedilmedikçe ilerlemez. Yanlış "rastgeleyi geçti" olasılığı en çok %2,5.
  - Mevduat ailesi: 3 × %0,833 = %2,5.
  - Bir adayın GEÇTİ alması için iki ölçüt de geçmelidir; tek aday için yanlış GEÇTİ
    olasılığı en çok %2,5.
  - Üç adayda herhangi bir yanlış GEÇTİ, o adayın doğru olan bir sıfır hipotezinin
    reddini gerektirir; bu hipotez ya rastgele ya mevduat ailesindedir. Birleşim
    sınırıyla olasılık **en çok %5**.
  - Örnek: K1 ve K2'de yalnız mevduat, K3'te yalnız rastgele sıfır hipotezi doğruysa
    olasılık ≈ %0,83 + %0,83 + %2,5 ≈ %4,2.
- **Karar (29.12.2026):** aile bazında en çok %5 kabul edildi. v1'de tek aday için
  sınır %2,5'ti; bu fark bilerek kabul edildi.

## 8. Duyarlılıklar

| Ad | Değişiklik | Rolü |
|---|---|---|
| D1 stopaj %0 | Mevduat s = 0 ile yeniden hesaplanır; rastgele farkı değişmez | Veto |
| D2 kayma | Sinyalde ve rastgelede c = 0,0045 (komisyon 0,002 + kayma 0,0025, tek yön); mevduat değişmez | Veto |
| D3 sıçrama %10,5 | Tutma süresinde en büyük günlük kapanış değişimi %10,5'i aşan pozisyonlar sinyalden ve her rastgele tekrardan çıkar (tam %10,5 kalır; %20 dışlamasına ek) | Veto |
| B1 kırılmalar dahil | §3.5'teki %20 dışlaması uygulanmaz | Yalnız bilgi, hükmü etkilemez |

- Duyarlılıklarda §6 aynen uygulanır (kümeler, %95 ve %98,33, en geniş).
- Not (D2): her pozisyon bir giriş ve bir çıkış yaptığı için kayma rastgele farkını
  neredeyse değiştirmez; asıl mevduat ölçütünü sınar.

## 9. Hükümler (aday başına)

Tanımlar:
- n = resmi sonuç sayısı (§3.6); n_m = mevduatı hesaplanabilen resmi sonuç.
- "Rastgele aralığı" = rastgele farkının %95 aralığı; "mevduat aralığı" = mevduat
  farkının %98,33 aralığı; ikisi de §6'daki en geniş kümeyle.
- e = ekonomik eşik: K1 ve K2'de **+0,5** puan (20 seans), K3'te **+1,5** puan (60
  seans). Gerekçe: gidiş-dönüş komisyonu 0,4 puan; bunun ancak biraz üstündeki
  üstünlük pratikte anlamsızdır (yılda ~6 puan).
- **Sayılan yıl:** karar gününün yılı; o yılda en az 30 resmi sonucu olan yıl.
- **En iyi yıl:** sayılan yıllar içinde rastgele farkı ortalaması en yüksek olan yıl.

Hükümler bu sırayla uygulanır:

1. **SINANMADI:** sabit sıra kırıldı (§7). Sonuçları "keşif" diye raporlanır.
2. **KARARSIZ (veri):** n < 300, YA DA n_m < 300, YA DA kırılma payı > %5.
3. **GEÇTİ:** hepsi birden:
   1. rastgele aralığının alt ucu > 0;
   2. mevduat aralığının alt ucu > 0;
   3. sayılan yılların en az %60'ında (pozitif × 100 ≥ 60 × sayılan) yıllık rastgele
      farkı ortalaması > 0 (6 yılda en az 4); sayılan yıl yoksa sağlanmaz;
   4. en iyi yılın bütün sinyalleri çıkarılınca kalanların rastgele farkı ortalaması
      > 0;
   5. tekrar döneminde (2012-2020) aynı adayın rastgele farkı nokta tahmini > 0;
   6. D1, D2 ve D3'ün her birinde 1 ve 2 yine sağlanır.
4. **KALDI:** biri yeter:
   - rastgele aralığının üst ucu < e;
   - mevduat aralığının üst ucu < 0.
5. **İZLEMEYE DEĞER:** GEÇTİ'nin 1, 3, 4 ve 5. şartları sağlanır, mevduat farkının
   nokta tahmini > 0, ve D1, D2, D3'ün her birinde rastgele alt ucu > 0 ve mevduat
   nokta tahmini > 0. Yalnız canlı sessiz izleme hakkı verir; gerçek para şartı
   değişmez.
6. **KARARSIZ:** diğer bütün durumlar.

Bilgi (v1 kaydı, hükme girmez): v1 hissenin rastgele farkı üst ucu +0,377 olduğundan
v1 bu tanımla KALDI olurdu.

## 10. Hükümden sonra ne olur

| Hüküm | v2 adayı | Canlı | Gerçek para | Aynı veriyle yeniden deneme | v1 |
|---|---|---|---|---|---|
| GEÇTİ | Açık kalır | Sessiz izleme: 36 ay ve en az 750 resmi sonuç. 12. ve 24. ayda yalnız "açıkça kötü" bakılır: rastgele farkının üst ucu < 0 ise izleme durur; ara bakışta başarı ilan edilmez | Yok. Mevcut Temel kurallar geçerli; canlı karar ölçütü izleme başlamadan, D7 planında ayrıca sabitlenir | Yok | Değişmez |
| İZLEMEYE DEĞER | Açık kalır, "mevduat kanıtı yok" notuyla | GEÇTİ ile aynı süre ve kontroller | Yok. Mevcut Temel kurallar geçerli; canlı karar ölçütü izleme başlamadan, D7 planında ayrıca sabitlenir | Yok | Değişmez |
| KALDI | Kapanır | Yok | Yok | Yok, varyant da yok | Değişmez |
| KARARSIZ | Bu veriyle kapanır | Yok | Yok | Yok; yeniden sınav yalnız yeni ön kayıt ve ileri tarihli veriyle | Değişmez |
| SINANMADI | Keşif raporu | Yok | Yok | Yok | Değişmez |

- Her hükümde v1'in canlı kuralları, ölçümü, karnesi ve mesajları değişmez.
- Birden çok aday GEÇTİ ya da İZLEMEYE DEĞER alırsa hangilerinin izleneceği D7
  planında kararlaştırılır.
- Canlı v2 izlemesi ayrı tabloya yazılır, Telegram'a sinyal gitmez ve ayrı planda (D7)
  yapılır.

## 11. Rapor

Aday ve yıl bazında (kural bazında değil), hüküm ve tekrar dönemi için ayrı:
- karar günü sayısı, sinyal sayısı, bütçe ya da lot yüzünden düşen sinyal sayısı,
  ölçülemeyen sinyal sayısı, tutma kırılması yüzünden çıkan sinyal sayısı ve
  kırılma payı;
- net getiri medyanı ve ortalaması; rastgeleyi, endeksi ve mevduatı yenme oranı;
- stop ve gap oranı; en kötü ve medyan düşüş;
- her küme için iki ölçütün aralıkları, hükümde kullanılan küme ve küme sayısı;
- rastgele ölçütünden düşen sinyal sayısı;
- K2'nin kapattığı hafta sayısı;
- duyarlılıklar (D1-D3, B1);
- yıllık tablo, en iyi yıl ve o yıl çıkarılınca kalan ortalama;
- sabit sıranın nerede kırıldığı;
- K3 için az küme sınırı notu.

Çıktılar: report.md, verdict.json, run_manifest.json (commit, tohumlar, paket ve
parametre özetleri, kural parmak izi), aday ve birim başına signals.csv ve
manifest.json. Canlı tablolara yazılmaz; koşuya veritabanı adresi ve secret
verilmez.

## 12. Güç (koşudan önce; yalnız v1 kayıtlarından)

v1 hisse hüküm birimi signals.csv (1700 resmi sonuç), sinyal başına fark ölçülerinin
kümeli standart hatası (puan / 20 seans):

| Küme | Küme sayısı | Rastgele SE | Mevduat SE |
|---|---|---|---|
| Hafta | 279 | 0,281 | 0,652 |
| Ay | 71 | 0,296 | 0,997 |
| Çeyrek | 24 | 0,334 | 1,200 |
| Yarıyıl | 12 | 0,303 | 1,340 |

Yakalanabilir en küçük fark %80 güçle hesaplandı:
- Rastgele (%95): ≈ 2,80 × SE. Mevduat (%98,33): ≈ 3,24 × SE.
- Mevduat noktası > 0 için gereken gerçek fark: ≈ 0,84 × SE.
- K1 beklenen sayısı: haftada 5 × 307 hafta ≈ 1530 sonuç. Çeyrek SE'si √(1700/1530)
  ≈ 1,05 ile ölçeklendi.

| Durum | Rastgele SE | Rastgele fark (%95) | Mevduat SE | Mevduat fark (%98,33) | Mevduat noktası > 0 (%80) |
|---|---|---|---|---|---|
| K1/K2, v1 benzeri varyans | 0,35 | 0,99 | 1,26 | 4,09 | 1,06 |
| K1/K2, SE × 1,5 (aynı hisseler art arda seçilebilir) | 0,53 | 1,48 | 1,89 | 6,13 | 1,59 |
| K3, kaba tahmin (60 seans) | ~0,59 | ~1,65 | ~2,60 | ~8,4 | ~2,2 |

- K3 satırı v1 kayıtlarından doğrudan çıkmaz, çünkü v1'de 60 seanslık getiri yok.
  Yarıyıl SE'si × √3 × 1,07 alındı (varyansın süreyle doğrusal büyüdüğü varsayımı,
  doğrulanmadı); yalnız yön gösterir.

**Sonuç (koşudan önce kabul edildi):**
- Rastgeleye karşı ~1,0-1,5 puan / 20 seans gerekir.
- Mevduata karşı %98,33 ile ~4-6 puan gerekir; v2 bunu büyük olasılıkla yakalayamaz.
- En olası sonuçlar KARARSIZ ya da İZLEMEYE DEĞER; GEÇTİ beklenmiyor.

## 13. Bilinen yanlılıklar ve v1'den farklar

- **Hayatta kalma:** evren bugünkü 100 hisse; geçmişte çıkan ya da batan hisseler yok.
  - Rastgele ölçütü yanlılığı iki tarafa büyük ölçüde eşit yansıtır, ama tamamen
    değil: momentum, sonradan BIST 100'e giren ve o yıllarda yükselişte olan hisseleri
    daha çok seçer.
  - Etki geçmişe gidildikçe büyür. Mevduat ölçütü daha iyimserdir.
  - GEÇTİ bile "iyimser üst sınır" diye okunur.
- **Makro bilgi:** dönemlerin piyasa geçmişi biliniyor; aday seçimi bu bilgiden
  tamamen bağımsız değildir.
- **Temettü:** Yahoo düzeltmesi temettüyü yeniden yatırılmış sayar; temettü stopajı
  düşülmez (iyimser).
- **Dolum:** ana hesapta kayma yok (D2'de var). Tavan/taban kilidi ve likidite yok
  sayılır.
- **Stopaj:** tarih boyunca sabit %17,5 (gerçekte değişti; D1'de %0).
- **Endeks kıyası:** XU100 fiyat endeksi, hisseler toplam getiri; yalnız bilgi.
- **v1'den farklar:**
  - haftalık karar (v1 her seans);
  - tekrar kuralı yok (v1'de 10 gün);
  - puan kuralları kullanılmaz;
  - eşit ağırlık (v1'de puanla orantılı);
  - ayrı rastgele tohumu;
  - karar anında %20/252 kırılma engeli (v1 koşusundan sonra eklendi, c16deff);
  - tutma süresinde %20 dışlaması ana hesapta;
  - aralıklar en geniş üç (K3'te iki) kümeyle, mevduat %98,33.
- **Canlıyla farklar** (v1 gerçek koşu kaydındaki ile aynı): testte elde tutulan
  pozisyon yok (bütçeden eldeki değer düşülmez); fiyatı gelmeyen sembol yok; bayat
  veri bekleme ve elle taramalar yok.

## 14. Tek koşu kuralı

- **Ayrı kilit:**
  - workflow `.github/workflows/backtest_v2_run.yml` (yalnız elle; varsayılan PROVA,
    sentetik veri);
  - kilit `backtest/v2/LOCK.json`, donmuş veri kaydı `backtest/v2/frozen.json`;
  - sonuçlar `backtest/v2/results/<koşu numarası>/`;
  - artifact adları `backtest-v2-<iş>-a<deneme>`.
  - v1'in workflow'u, kilidi ve dosyaları kullanılmaz ve değişmez.
- **Onay metni:** `GERCEK V2 KOSU 51931110484`. Koşu adı "PROVA - " ya da
  "RAPOR - " ile başlamıyorsa gerçek sayılır; prova kilide girmez.
- **Gerçek koşu BİR KEZ yapılır.** Sonuç görüldükten sonra parametre, tohum, dönem ya
  da kod değiştirilerek tekrarlanmaz.
- **Teknik hata:** hüküm artifact'ı yüklenmeden önceki her düşüş (çökme, zaman aşımı,
  iptal, runner hatası, artifact indirme hatası).
  - Yalnız bu durumda aynı kod ve parametrelerle tekrarlanır.
  - ~~Her deneme (tarih, koşu numarası, deneme, commit, hata) bu belgeye kaydedilir.~~
    (29.12.2026, koşudan önce değişti; bkz. Değişiklik kaydı)
  - Teknik hatayla düşen denemeler bu belgeye hüküm üretildikten SONRA, topluca yazılır
    (tarih, koşu numarası, deneme, commit, hata). O zamana kadar kayıt GitHub koşu
    geçmişidir. Sebep: kod dondurma aralığında bu belgeyi değiştirmek dondurmayı bozar
    (o aralıkta yalnız `backtest/v2/frozen.json` değişebilir). Kod hatası istisnasındaki
    `backtest/v2/fixes.json` kuralı aynı kalır.
  - Hüküm işi düşerse sinyal, getiri ya da ara sonuç hiçbir log ya da artifact'a
    yazılmaz; hata yalnız sınıf ve konumla görünür.
- **Hüküm üretilmiş sayılır:** prova olmayan bir v2 koşusunun herhangi bir denemesinde
  "hukum" işi başarılıysa YA DA adı `backtest-v2-hukum-` ile başlayan bir artifact
  varsa (süresi dolmuş ya da iş sonradan düşmüş olsa da). Bundan sonra hesap yapan
  gerçek koşu reddedilir. Durum belirlenemezse RET.
- **Her gerçek denemede** paket özeti, parametre özeti ve kural parmak izi (sabit
  sentetik paketle hesaplanır) ilk doğrulanmış denemeyle aynı olmalı; farklıysa RET.
- **Kod dondurma:**
  - v2 dondurma commit'i, `backtest/v2/frozen.json`'ın eklendiği commit'tir. O
    commit'ten koşuya kadar yalnız bu dosya değişebilir; başka dosya değiştiyse koşu
    durur.
  - Bu aralıkta main'e başka push yapılmaz.
- **Kod hatası istisnası:** hiçbir sonuç görülmediyse, yalnız çökmeyi gideren düzeltme
  yeni bir commit'le yapılabilir.
  - Değişebilecek dosyalar yalnız `src/backtest/v2/**`, `tests/**` ve
    `backtest/v2/fixes.json`.
  - Kayıt: düşen koşu, deneme, commit, gerekçe, hata satırı. Kilit yeni commit'i
    yalnız bu kayıt varsa kabul eder.
  - Veri, parametre özeti ve kural parmak izi aynı kalmalı.
  - Canlı koddan gelen çökmede DUR, karar kullanıcıda.
- **Rapor düşerse:** önce aynı koşuda "Re-run failed jobs" (hesap tekrarlanmaz). Rapor
  kodunda hata varsa RAPOR koşusu yapılır:
  - hesap yok; hüküm CSV'lerden yeniden hesaplanır ve kayıtlı verdict.json ile bayt
    bayt aynı değilse durur;
  - kaynak koşunun commit'inden bu yana yalnız `src/backtest/v2/report.py`, `tests/**`,
    belgeler ve `backtest/v2/LOCK.json` değişebilir.
- **Koşunun güvenliği:** hesap ağsız ve sessiz çalışır; koşuda secret ve veritabanı
  adresi yok.
- **Koşu sonunda repoya alınanlar:** report.md, verdict.json, manifest'ler,
  signals.csv dosyaları ve `backtest/v2/LOCK.json` (artifact silinince denetim izi
  kalsın).
- **Hedef son tarih:** gerçek koşu en geç **28.02.2027**.
  - v1 paket artifact'ının bitişi Actions → "veri dondur" → koşu 51931110484 →
    Artifacts kutusunda (`backtest-frozen`) ya da API
    `GET /repos/<sahip>/<repo>/actions/runs/51931110484/artifacts` (`expires_at`)
    ile görülür.
  - Beklenen bitiş ~26.03.2027 (doğrulanmadı). Artifact süresi dolmuşsa **DUR**; karar
    kullanıcıda. Yeni dondurma ancak bu belgeye değişiklik kaydıyla ve koşudan önce
    yapılabilir.

## 15. Doğrulama testleri (kod dilimlerinde; yalnız sentetik veri)

- **İleriye bakma:**
  - D'den sonraki hisse ve XU100 mumları değişince D ve öncesindeki seçimler ve
    rastgele havuz aynı kalır.
  - D günü XU100 mumu değişince K2 rejimi aynı kalır.
  - RS'de son 20 mum değişince RS aynı kalır.
- **Bilinen değerler:** elle kurulmuş seriyle RS; sabit ölçek çarpanında RS aynı.
- **Havuz:** D mumu olmayan hisse havuzda yok. Varlık listesi karıştırılınca çıktı bayt
  bayt aynı; eşit RS'de sembol sırası.
- **Kırılma:** RS penceresinin %20/252 engelinin içinde kaldığı gösterilir. Tutma
  süresinde tam %20 kalır, %20,01 çıkar; sinyalde ve rastgelede aynı.
- **Stopsuz yol:** stop = 0 iken çıkış her zaman "horizon".
- **Ufuk sınırı:** K1/K2 20. seans ve K3 60. seans; sınır günleri.
- **Bilinen cevap:**
  - saf rastgele senaryoda |t| < 3;
  - 12-1 kazananlarına +%1 kaymada t > 3, −%1'de t < −3;
  - ekilmiş düşüş rejiminde K2 sinyal vermez.
- **Bootstrap:** bilinen örnekte 0,8333 / 99,1667 yüzdelikleri; en geniş küme seçimi
  ve eşitlik sırası.
- **Hüküm sınırları:** 299/300; aralık tam 0; tam e; 29/30 sonuçlu yıl; 4/6 yıl; en iyi
  yıl çıkarılınca tam 0; mevduat noktası tam 0; sıra kırılması; kırılma payı tam %5.
- **Sızıntı:** v1 sızıntı testinin v2 komutlarıyla tekrarı.
- **v1 korunur:** `backtest/LOCK.json`, `backtest/frozen.json`, `backtest/results/**`,
  `backtest_run.yml` ve `backtest_freeze.yml` özetleri c16deff değerlerinde kalır.

## 16. Kaynaklar

### 16.1 Literatür (künyeler bu çalışmada açılıp doğrulanmadı)

Gerekçe olarak anılır; hiçbir eşik bu kaynaklardaki sayılarla ayarlanmadı.
- Jegadeesh, N. ve Titman, S. (1993), 3-12 aylık momentum ve üst üste binen
  portföyler.
- Jegadeesh, N. (1990), kısa vadeli (1 ay) geri dönüş.
- Asness, C., Moskowitz, T. ve Pedersen, L. (2013), "Value and Momentum Everywhere",
  12-1 tanımı.
- Fama-French momentum faktörü (UMD), önceki 2-12 ay.
- Rouwenhorst, K. G. (1999); Griffin, J., Ji, X. ve Martin, J. S. (2003): gelişen
  piyasalarda momentum.
- Cooper, M., Gutierrez, R. ve Hameed, A. (2004): piyasa durumu ve momentum.
- Faber, M. (2007): 10 aylık hareketli ortalama ile zamanlama.
- Maurer, W., Hothorn, L. ve Lehmacher, W. (1995): sabit sıralı çoklu test.
- Cameron, A. C., Gelbach, J. ve Miller, D. (2008): az kümeli bootstrap.

### 16.2 Doğrulanmamış olgu iddiaları

- BIST'e özgü momentum kanıtı (karışık olduğu biliniyor; kaynak yok).
- Literatürdeki momentum primi büyüklüğü (ABD'de ayda ~%0,5-1).
- BIST günlük ±%10 fiyat sınırının geçmişteki yürürlük tarihleri.
- Hisse alım-satım kazancı stopajının %0 olması (GVK geçici 67; Ocak 2027 kontrolü).
- Temettü stopajı oranı.
- Kayma %0,25'in BIST 100 için makul üst sınır olması.
- v1 paket artifact'ının bitiş tarihi (~26.03.2027; repo saklama ayarı).
- Az kümeli bootstrap için güvenli küme sayısı eşiği.
- K3 güç satırındaki varyans varsayımı.
- Tarihsel BIST 100 üyeliğinin ücretsiz ve eksiksiz bulunabilirliği (araştırılmadı,
  kullanıcı kararı).

### 16.3 Doğrulanmış (repo ve paketten)

- v1 sayıları: backtest/results/51935948748/ (verdict.json, report.md, signals.csv).
- Paket özeti ve XU100 sayımı: §2.3.
- Karar günü sayıları, K3 son günü ve küme sayıları: canlı seans takvimiyle.
- Kural tanımları: kodda (inspect_candles, allocate, measure_horizon,
  deposit_return_pct, rank_symbols, bootstrap.distribution).

## Değişiklik kaydı

- 29.12.2026: ilk sürüm (ön kayıt; hiçbir v2 sonucu görülmedi, deneme koşusu yok).
- 29.12.2026 (kullanıcı onayıyla iki düzeltme; koşudan önce, hiçbir v2 sonucu
  görülmedi, kod yazılmadı):
  1. §14 teknik hata kaydı: denemeler bu belgeye her denemeden sonra değil, hüküm
     üretildikten SONRA topluca yazılır; o zamana kadar kayıt GitHub koşu geçmişidir.
     Sebep: kod dondurma aralığında yalnız `backtest/v2/frozen.json` değişebilir; belgeyi
     her denemede değiştirmek dondurmayı bozardı. `fixes.json` kuralı değişmedi.
  2. §7 sabit sıra: sıranın ilerlemesi için önceki adayın kırılma payının da ≤ %5
     olması şart (n ≥ 300 ve rastgele alt ucu > 0 aynı). Sebep: kırılma payı > %5 olan
     aday §9 gereği KARARSIZ (veri) olur; verisi kirli sayılan bir adayın rastgele
     sonucu sıradaki adayların sınanmasını açmamalı.
