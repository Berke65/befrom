# Befrom Yol Haritası

Kişisel, orta vadeli (1-4 hafta) yatırım fırsatı tarayıcısı. İlk 4-8 hafta
gerçek para yok, sadece izleme. Mesajlar yatırım tavsiyesi değildir.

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
- [ ] Testsiz canlı iş yeşil
- [ ] healthchecks cron moduna geçti (Europe/Istanbul):
      bist 30 18 * * 1-5 / 3 sa, crypto 0 9,21 * * * / 90 dk,
      evaluate 0 19 * * * / 90 dk

## Faz 2A: Etkileşim
- [x] Cloudflare Worker: Telegram webhook, butonlara anında cevap
- [x] Sinyal başına butonlar: Aldım / Farklı aldım / Almadım
- [x] 24 saat "Kararı değiştir", cevapsızda 1 gün sonra hatırlatma,
      3 gün sonra expired (hisse/gümüş işlem günü, kripto takvim günü)
- [x] Expired sinyalde 7 gün "Aslında karar verdim"
- [x] Alt menü: Portföyüm | Kaçırdıklarım | Karne | İşlem ekle
- [x] Ortalama maliyet (komisyon dahil), fazla satış reddi, tutarsızlık uyarısı
- [ ] Uçtan uca Telegram testi (nakit ekle, karar, kararı değiştir,
      fazla satış, Kaçırdıklarım, Karne; butonlar 1-2 sn)
- [ ] Neon tablolarını gözle kontrol

## Faz 2B 1. tur: gölge, kıyas, gümüş eşiği, bütçe
- [x] Gölge portföy: her sinyal karardan bağımsız, sonraki mumun açılışıyla
      sanal pozisyon; stop kırılınca veya en uzun vadede kapanır (hisse/gümüş
      20 işlem günü, kripto 30 gün); günlük snapshot
- [x] Kıyaslar: BIST 100, mevduat (TCMB EVDS, EVDS_API_KEY), dolar,
      gram altın (GC=F × USDTRY / 31.1035), rastgele seçim portföyü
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
      kapanış/hacim sütunu gölge portföy dilimine eklendi, 1 hafta sonra
      karşılaştırılacak

## Faz 2B 2. tur: kaçırdıklarım, stop, karne
- [ ] Kaçırdıklarım: "alsaydın +X TL (%Y)", stop olur muydu, toplam
- [ ] Sinyal detayı: giriş, bugün, en yüksek/en düşük, stop durumu, kıyaslar
- [ ] Stop uyarıları butonlu: [Sattım] [Tutuyorum]
- [ ] Haftalık karne (pazar 20:00): tutma oranı, ortalama getiri, kıyaslar,
      en iyi/en kötü, kural bazında başarı, senin seçimlerin vs sistem,
      50 sonuç altında güvenilmezlik uyarısı

## Faz 2C: Güvenlik ağı
- [ ] Haftalık pg_dump, BACKUP_PASSPHRASE ile gpg şifreli, Actions
      artifact 90 gün, Neon sürümüyle uyumlu pg_dump

## Faz 3: Öğrenme
- [ ] Tüm sinyallerin sonuçlarıyla kural ağırlıkları (kullanıcı kararları
      etkilemez), 50-100 sonuç olmadan değişmez
- [ ] Geriye dönük test (backtesting.py / vectorbt), komisyon dahil,
      eğitim/test ayrımı, hayatta kalan yanılgısı notu
- [ ] Sonra: kullanıcı tercihlerinden öğrenme
- [ ] İleride: scikit-learn / LightGBM

## Faz 4: Panel
- [ ] Telegram Mini App (Cloudflare, ücretsiz), Streamlit yerine

## Teknik notlar
- Worker tetik anahtarı GitHub'da WORKER_GITHUB_TOKEN; deploy bunu Worker'a
  GITHUB_DISPATCH_TOKEN olarak yükler, değer loga yazılmaz. Yenileme (90
  günde bir): GitHub secret'ını güncelle, deploy_worker işini elle çalıştır.
  401/403'te Worker günde bir Telegram uyarısı atar.
- Migration'lar geriye uyumlu yazılır (önce ekle, sonra kullan, sonra sil).
  Migration'ı yalnız deploy workflow'u uygular.
- Slot, planlanan andan hesaplanır, çalışmanın başladığı andan değil.
- Testler gerçek saate ve canlı veriye bağlı olamaz; saat parametreyle verilir.
- Yahoo BIST günlük mumu akşam anlık fiyattan oluşur, kesinleşmiş hali ertesi gün geç gelir.
- GitHub yedek cron'u 13 saate kadar gecikebilir; geç gelen cron önceki slotu hesaplar.
- GitHub runner'ları ABD'de: konum kısıtlı API'leri Actions'ta test et.
- BtcTurk'te BNB çifti yok; BNB her zaman CoinGecko ile kıyaslanır.
- pandas-ta 0.4.71b0'a sabit (beta); sorun çıkarsa göstergeleri kendi koda taşı.
- Private repo: ayda 2.000 Actions dakikası, kullanımı izle.
- GitGuardian repoyu izliyor, açık kalsın.
- Çalışma düzeni: plan → kontrol → onay → dilim dilim commit, her dilimde
  push + CI yeşil.
- İleride (gelir olursa): küçük VPS, KAP/haber analizi için AI API,
  lisanslı anlık BIST verisi.
