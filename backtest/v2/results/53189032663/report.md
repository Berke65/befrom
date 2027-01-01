# Kural geliştirme (v2) geriye dönük test sonucu

## Özet

- K1: **KARARSIZ**: ne açık bir üstünlük ne açık bir başarısızlık görüldü.
- K2: **SINANMADI**: sabit sıra önceki adayda kırıldığı için sınanmadı; sonuçları yalnız keşif.
- K3: **SINANMADI**: sabit sıra önceki adayda kırıldığı için sınanmadı; sonuçları yalnız keşif.

Sabit sıra K1 → K2 → K3: sıra K1'de kırıldı: K1 rastgele alt ucu > 0 değil. Sınanmayan: K2, K3.

Farklar yüzde puanıdır (sinyal başına). Rastgele ölçütü %95, mevduat ölçütü %98,33 aralıkla; hüküm her ölçütte en geniş küme aralığıyla ve yuvarlanmamış değerlerle verildi (docs/BACKTEST_V2.md §6-§9). Gerçek para kuralı değişmez.

## K1: 12-1 göreli güç, haftalık, en güçlü 5 (2×ATR stop, 20 seans)

Hüküm: **KARARSIZ**: ne açık bir üstünlük ne açık bir başarısızlık görüldü.

- sağlanmadı: 1 rastgele aralığının alt ucu > 0
- sağlanmadı: D1: rastgele alt ucu > 0 ve mevduat nokta tahmini > 0
- sağlanmadı: D2: rastgele alt ucu > 0 ve mevduat nokta tahmini > 0
- sağlanmadı: D3: rastgele alt ucu > 0 ve mevduat nokta tahmini > 0
- GEÇTİ için eksik: 2 mevduat aralığının alt ucu > 0
- GEÇTİ için eksik: 6 D1: rastgele ve mevduat alt ucu > 0
- GEÇTİ için eksik: 6 D2: rastgele ve mevduat alt ucu > 0
- GEÇTİ için eksik: 6 D3: rastgele ve mevduat alt ucu > 0

Şimdi ne olacak: bu veriyle kapanır; yeniden sınav yalnız yeni ön kayıt ve ileri tarihli veriyle.

### Sayılar (hüküm dönemi)

- Karar günü 307
- Seçim 1526; bütçe ya da lot yüzünden düşen 14; sinyal 1512.
- Ölçülemeyen 0; ölçülebilir 1512; tutma kırılmasıyla çıkan 6.
- Kırılma payı %0,4 (6/1512; sınır %5, aşmıyor).
- Resmi sonuç n = 1506 (en az 300); mevduatı hesaplanabilen n_m = 1506; rastgele ölçütünden düşen 0; mevduat ölçütünden düşen 0.

Net getiri medyanı -3,53, ortalaması +2,38 (%); rastgeleyi yenme %39,4, endeksi yenme %38,8, mevduatı yenme %40,3; stop ya da gap %42,4; en kötü düşüş -25,06, medyan düşüş -7,88 (%).

### Aralıklar (puan)

| Ölçüt | n | Nokta tahmini | Küme (sayı) | Alt | Üst | Hüküm aralığı |
|---|---|---|---|---|---|---|
| Rastgele farkı (%95) | 1506 | +0,369 | hafta (306) | -0,438 | +1,179 |  |
| Rastgele farkı (%95) | 1506 | +0,369 | ay (71) | -0,884 | +1,696 |  |
| Rastgele farkı (%95) | 1506 | +0,369 | çeyrek (24) | -1,017 | +1,691 | **seçildi** |
| Mevduat farkı (%98,33) | 1506 | +0,999 | hafta (306) | -0,508 | +2,574 |  |
| Mevduat farkı (%98,33) | 1506 | +0,999 | ay (71) | -1,798 | +3,910 |  |
| Mevduat farkı (%98,33) | 1506 | +0,999 | çeyrek (24) | -2,254 | +4,517 | **seçildi** |

Ekonomik eşik e = +0,5 puan.

### Yıllar (hüküm dönemi)

| Yıl | Resmi sonuç | Rastgele farkı ort. | Sayıldı (≥ 30) | Artı | Net medyan | Rastgeleyi yenme | Mevduatı yenme | Stop/gap |
|---|---|---|---|---|---|---|---|---|
| 2021 | 258 | -0,330 | evet | hayır | -5,62 | %35,3 | %36,0 | %44,6 |
| 2022 | 257 | +0,049 | evet | evet | +4,65 | %38,9 | %56,8 | %33,5 |
| 2023 | 251 | +1,963 | evet | evet | -2,98 | %43,0 | %44,6 | %40,2 |
| 2024 | 253 | -0,522 | evet | hayır | -2,03 | %42,7 | %39,5 | %41,9 |
| 2025 | 260 | +0,878 | evet | evet | -4,33 | %39,6 | %34,2 | %45,8 |
| 2026 | 227 | +0,176 | evet | evet | -7,07 | %37,0 | %29,5 | %49,3 |

En iyi yıl 2023; o yılın sinyalleri çıkarılınca kalan rastgele farkı ortalaması +0,051 puan.

### Tekrar dönemi (2012-2020)

Resmi sonuç 2344; düşen 0; ölçülemeyen 0; tutma kırılmasıyla çıkan 6. Rastgele farkı nokta tahmini +0,764 puan (n = 2344; şart > 0); aralık +0,025 / +1,514 (çeyrek), yalnız bilgi. Net medyan -1,73, rastgeleyi yenme %40,0.

### Duyarlılıklar

| Hesap | Dahil | Rastgele nokta | Rastgele aralığı | Mevduat nokta | Mevduat aralığı |
|---|---|---|---|---|---|
| Ana hesap | 1506 | +0,369 | -1,017 / +1,691 (çeyrek) | +0,999 | -2,254 / +4,517 (çeyrek) |
| D1 stopaj %0 (veto) | 1506 | +0,369 | -1,017 / +1,691 (çeyrek) | +0,748 | -2,512 / +4,250 (çeyrek) |
| D2 kayma %0,25/yön (veto) | 1506 | +0,368 | -1,012 / +1,682 (çeyrek) | +0,489 | -2,749 / +3,989 (çeyrek) |
| D3 %10,5 sıçrama dışlaması (veto) | 1503 | +0,394 | -0,968 / +1,703 (çeyrek) | +0,988 | -2,272 / +4,517 (çeyrek) |
| B1 kırılmalar dahil (yalnız bilgi) | 1512 | +0,424 | -1,015 / +1,813 (çeyrek) | +1,061 | -2,335 / +4,776 (çeyrek) |

GEÇTİ şartları:
- ✗ 1 rastgele aralığının alt ucu > 0
- ✗ 2 mevduat aralığının alt ucu > 0
- ✓ 3 sayılan yılların en az %60'ında yıllık rastgele farkı > 0
- ✓ 4 en iyi yıl çıkarılınca kalan rastgele farkı > 0
- ✓ 5 tekrar döneminde (2012-2020) rastgele farkı nokta tahmini > 0
- ✗ 6 D1: rastgele ve mevduat alt ucu > 0
- ✗ 6 D2: rastgele ve mevduat alt ucu > 0
- ✗ 6 D3: rastgele ve mevduat alt ucu > 0

KALDI şartları (biri yeter):
- ✗ rastgele aralığının üst ucu < +0,5
- ✗ mevduat aralığının üst ucu < 0

İZLEMEYE DEĞER şartları:
- ✗ 1 rastgele aralığının alt ucu > 0
- ✓ 3 sayılan yılların en az %60'ında yıllık rastgele farkı > 0
- ✓ 4 en iyi yıl çıkarılınca kalan rastgele farkı > 0
- ✓ 5 tekrar döneminde (2012-2020) rastgele farkı nokta tahmini > 0
- ✓ mevduat farkı nokta tahmini > 0
- ✗ D1: rastgele alt ucu > 0 ve mevduat nokta tahmini > 0
- ✗ D2: rastgele alt ucu > 0 ve mevduat nokta tahmini > 0
- ✗ D3: rastgele alt ucu > 0 ve mevduat nokta tahmini > 0

## K2: K1 + XU100 200 günlük ortalama filtresi

Hüküm: **SINANMADI**: sabit sıra önceki adayda kırıldığı için sınanmadı; sonuçları yalnız keşif.

- sıra K1'de kırıldı: K1 rastgele alt ucu > 0 değil

Şimdi ne olacak: keşif raporu; canlı izleme ve gerçek para yok.

Bu aday sınanmadı; aşağıdaki sayılar yalnız keşiftir, hüküm değildir.

### Sayılar (hüküm dönemi)

- Karar günü 307; XU100 filtresinin kapattığı hafta 47
- Seçim 1291; bütçe ya da lot yüzünden düşen 14; sinyal 1277.
- Ölçülemeyen 0; ölçülebilir 1277; tutma kırılmasıyla çıkan 6.
- Kırılma payı %0,5 (6/1277; sınır %5, aşmıyor).
- Resmi sonuç n = 1271 (en az 300); mevduatı hesaplanabilen n_m = 1271; rastgele ölçütünden düşen 0; mevduat ölçütünden düşen 0.

Net getiri medyanı -3,63, ortalaması +2,82 (%); rastgeleyi yenme %39,8, endeksi yenme %39,5, mevduatı yenme %41,1; stop ya da gap %43,0; en kötü düşüş -25,06, medyan düşüş -7,95 (%).

### Aralıklar (puan)

| Ölçüt | n | Nokta tahmini | Küme (sayı) | Alt | Üst | Hüküm aralığı |
|---|---|---|---|---|---|---|
| Rastgele farkı (%95) | 1271 | +0,665 | hafta (259) | -0,268 | +1,628 |  |
| Rastgele farkı (%95) | 1271 | +0,665 | ay (64) | -0,841 | +2,215 |  |
| Rastgele farkı (%95) | 1271 | +0,665 | çeyrek (23) | -0,953 | +2,158 | **seçildi** |
| Mevduat farkı (%98,33) | 1271 | +1,502 | hafta (259) | -0,244 | +3,315 |  |
| Mevduat farkı (%98,33) | 1271 | +1,502 | ay (64) | -1,687 | +4,958 |  |
| Mevduat farkı (%98,33) | 1271 | +1,502 | çeyrek (23) | -2,273 | +5,399 | **seçildi** |

Ekonomik eşik e = +0,5 puan.

### Yıllar (hüküm dönemi)

| Yıl | Resmi sonuç | Rastgele farkı ort. | Sayıldı (≥ 30) | Artı | Net medyan | Rastgeleyi yenme | Mevduatı yenme | Stop/gap |
|---|---|---|---|---|---|---|---|---|
| 2021 | 203 | +0,062 | evet | evet | -7,39 | %36,5 | %34,0 | %50,2 |
| 2022 | 257 | +0,049 | evet | evet | +4,65 | %38,9 | %56,8 | %33,5 |
| 2023 | 251 | +1,963 | evet | evet | -2,98 | %43,0 | %44,6 | %40,2 |
| 2024 | 203 | -0,512 | evet | hayır | -5,33 | %41,4 | %36,5 | %45,3 |
| 2025 | 175 | +1,917 | evet | evet | -4,34 | %40,6 | %33,7 | %45,7 |
| 2026 | 182 | +0,529 | evet | evet | -6,20 | %37,9 | %34,6 | %47,3 |

En iyi yıl 2023; o yılın sinyalleri çıkarılınca kalan rastgele farkı ortalaması +0,346 puan.

### Tekrar dönemi (2012-2020)

Resmi sonuç 1504; düşen 0; ölçülemeyen 0; tutma kırılmasıyla çıkan 6. Rastgele farkı nokta tahmini +1,345 puan (n = 1504; şart > 0); aralık +0,409 / +2,343 (ay), yalnız bilgi. Net medyan -1,37, rastgeleyi yenme %41,0.

### Duyarlılıklar

| Hesap | Dahil | Rastgele nokta | Rastgele aralığı | Mevduat nokta | Mevduat aralığı |
|---|---|---|---|---|---|
| Ana hesap | 1271 | +0,665 | -0,953 / +2,158 (çeyrek) | +1,502 | -2,273 / +5,399 (çeyrek) |
| D1 stopaj %0 (veto) | 1271 | +0,665 | -0,953 / +2,158 (çeyrek) | +1,261 | -2,507 / +5,164 (çeyrek) |
| D2 kayma %0,25/yön (veto) | 1271 | +0,662 | -0,948 / +2,147 (çeyrek) | +0,989 | -2,767 / +4,867 (çeyrek) |
| D3 %10,5 sıçrama dışlaması (veto) | 1268 | +0,697 | -0,899 / +2,170 (çeyrek) | +1,489 | -2,330 / +5,397 (çeyrek) |
| B1 kırılmalar dahil (yalnız bilgi) | 1277 | +0,710 | -0,885 / +2,376 (ay) | +1,573 | -2,431 / +5,693 (çeyrek) |

GEÇTİ şartları:
- ✗ 1 rastgele aralığının alt ucu > 0
- ✗ 2 mevduat aralığının alt ucu > 0
- ✓ 3 sayılan yılların en az %60'ında yıllık rastgele farkı > 0
- ✓ 4 en iyi yıl çıkarılınca kalan rastgele farkı > 0
- ✓ 5 tekrar döneminde (2012-2020) rastgele farkı nokta tahmini > 0
- ✗ 6 D1: rastgele ve mevduat alt ucu > 0
- ✗ 6 D2: rastgele ve mevduat alt ucu > 0
- ✗ 6 D3: rastgele ve mevduat alt ucu > 0

KALDI şartları (biri yeter):
- ✗ rastgele aralığının üst ucu < +0,5
- ✗ mevduat aralığının üst ucu < 0

İZLEMEYE DEĞER şartları:
- ✗ 1 rastgele aralığının alt ucu > 0
- ✓ 3 sayılan yılların en az %60'ında yıllık rastgele farkı > 0
- ✓ 4 en iyi yıl çıkarılınca kalan rastgele farkı > 0
- ✓ 5 tekrar döneminde (2012-2020) rastgele farkı nokta tahmini > 0
- ✓ mevduat farkı nokta tahmini > 0
- ✗ D1: rastgele alt ucu > 0 ve mevduat nokta tahmini > 0
- ✗ D2: rastgele alt ucu > 0 ve mevduat nokta tahmini > 0
- ✗ D3: rastgele alt ucu > 0 ve mevduat nokta tahmini > 0

## K3: K1 seçimi, 60 seans, stopsuz

Hüküm: **SINANMADI**: sabit sıra önceki adayda kırıldığı için sınanmadı; sonuçları yalnız keşif.

- sıra K1'de kırıldı: K1 rastgele alt ucu > 0 değil

Şimdi ne olacak: keşif raporu; canlı izleme ve gerçek para yok.

Bu aday sınanmadı; aşağıdaki sayılar yalnız keşiftir, hüküm değildir.

### Sayılar (hüküm dönemi)

- Karar günü 299
- Seçim 1486; bütçe ya da lot yüzünden düşen 14; sinyal 1472.
- Ölçülemeyen 0; ölçülebilir 1472; tutma kırılmasıyla çıkan 49.
- Kırılma payı %3,3 (49/1472; sınır %5, aşmıyor).
- Resmi sonuç n = 1423 (en az 300); mevduatı hesaplanabilen n_m = 1423; rastgele ölçütünden düşen 0; mevduat ölçütünden düşen 0.

Net getiri medyanı +4,50, ortalaması +11,86 (%); rastgeleyi yenme %44,8, endeksi yenme %46,8, mevduatı yenme %47,2; stop ya da gap %0,0; en kötü düşüş -70,75, medyan düşüş -13,35 (%).

### Aralıklar (puan)

| Ölçüt | n | Nokta tahmini | Küme (sayı) | Alt | Üst | Hüküm aralığı |
|---|---|---|---|---|---|---|
| Rastgele farkı (%95) | 1423 | -0,139 | çeyrek (23) | -4,444 | +4,113 | **seçildi** |
| Rastgele farkı (%95) | 1423 | -0,139 | yarıyıl (12) | -3,436 | +2,955 |  |
| Mevduat farkı (%98,33) | 1423 | +5,839 | çeyrek (23) | -5,651 | +19,698 | **seçildi** |
| Mevduat farkı (%98,33) | 1423 | +5,839 | yarıyıl (12) | -5,955 | +18,271 |  |

Ekonomik eşik e = +1,5 puan.

### Yıllar (hüküm dönemi)

| Yıl | Resmi sonuç | Rastgele farkı ort. | Sayıldı (≥ 30) | Artı | Net medyan | Rastgeleyi yenme | Mevduatı yenme | Stop/gap |
|---|---|---|---|---|---|---|---|---|
| 2021 | 258 | -5,928 | evet | hayır | -3,54 | %31,8 | %39,1 | %0,0 |
| 2022 | 237 | +1,832 | evet | evet | +30,60 | %51,1 | %73,0 | %0,0 |
| 2023 | 238 | +5,206 | evet | evet | +16,36 | %46,2 | %59,7 | %0,0 |
| 2024 | 253 | -1,435 | evet | hayır | +2,20 | %47,0 | %38,7 | %0,0 |
| 2025 | 260 | +1,066 | evet | evet | +2,98 | %47,3 | %42,3 | %0,0 |
| 2026 | 177 | -1,447 | evet | hayır | -7,48 | %46,3 | %27,1 | %0,0 |

En iyi yıl 2023; o yılın sinyalleri çıkarılınca kalan rastgele farkı ortalaması -1,213 puan.

### Tekrar dönemi (2012-2020)

Resmi sonuç 2329; düşen 0; ölçülemeyen 0; tutma kırılmasıyla çıkan 21. Rastgele farkı nokta tahmini +2,123 puan (n = 2329; şart > 0); aralık -0,192 / +4,506 (yarıyıl), yalnız bilgi. Net medyan +3,36, rastgeleyi yenme %47,4.

### Duyarlılıklar

| Hesap | Dahil | Rastgele nokta | Rastgele aralığı | Mevduat nokta | Mevduat aralığı |
|---|---|---|---|---|---|
| Ana hesap | 1423 | -0,139 | -4,444 / +4,113 (çeyrek) | +5,839 | -5,651 / +19,698 (çeyrek) |
| D1 stopaj %0 (veto) | 1423 | -0,139 | -4,444 / +4,113 (çeyrek) | +4,715 | -6,895 / +18,653 (çeyrek) |
| D2 kayma %0,25/yön (veto) | 1423 | -0,139 | -4,422 / +4,093 (çeyrek) | +5,281 | -6,154 / +19,073 (çeyrek) |
| D3 %10,5 sıçrama dışlaması (veto) | 1385 | +0,667 | -3,339 / +4,699 (çeyrek) | +6,839 | -5,855 / +21,809 (yarıyıl) |
| B1 kırılmalar dahil (yalnız bilgi) | 1472 | +0,427 | -4,487 / +5,734 (çeyrek) | +6,267 | -6,560 / +21,923 (çeyrek) |

GEÇTİ şartları:
- ✗ 1 rastgele aralığının alt ucu > 0
- ✗ 2 mevduat aralığının alt ucu > 0
- ✗ 3 sayılan yılların en az %60'ında yıllık rastgele farkı > 0
- ✗ 4 en iyi yıl çıkarılınca kalan rastgele farkı > 0
- ✓ 5 tekrar döneminde (2012-2020) rastgele farkı nokta tahmini > 0
- ✗ 6 D1: rastgele ve mevduat alt ucu > 0
- ✗ 6 D2: rastgele ve mevduat alt ucu > 0
- ✗ 6 D3: rastgele ve mevduat alt ucu > 0

KALDI şartları (biri yeter):
- ✗ rastgele aralığının üst ucu < +1,5
- ✗ mevduat aralığının üst ucu < 0

İZLEMEYE DEĞER şartları:
- ✗ 1 rastgele aralığının alt ucu > 0
- ✗ 3 sayılan yılların en az %60'ında yıllık rastgele farkı > 0
- ✗ 4 en iyi yıl çıkarılınca kalan rastgele farkı > 0
- ✓ 5 tekrar döneminde (2012-2020) rastgele farkı nokta tahmini > 0
- ✓ mevduat farkı nokta tahmini > 0
- ✗ D1: rastgele alt ucu > 0 ve mevduat nokta tahmini > 0
- ✗ D2: rastgele alt ucu > 0 ve mevduat nokta tahmini > 0
- ✗ D3: rastgele alt ucu > 0 ve mevduat nokta tahmini > 0

K3 notu: hüküm 23 çeyrek ve 12 yarıyılla verilir. Az kümeli yüzdelik bootstrap aralığı dar çıkarma eğilimindedir; 12 kümede %98,33'ün kuyruğu birkaç uç yarıyıla bağlıdır. K3 hükmü bu yüzden en zayıf hükümdür (§6). Ek kural yoktur.
