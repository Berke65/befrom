# Yol Haritası

## Kararlar
- Vade: orta vade (1-4 hafta), günlük mum
- Veritabanı: PostgreSQL (Neon), SQLAlchemy + Alembic
- Çalıştırma: GitHub Actions (private repo)
- Bildirim: Telegram
- Varlıklar: BIST 100 (BIST 30 işaretli), gram gümüş TL, 10 kripto (TRY)

## Faz 1: Tarama + kayıt + sonuç ölçme ✅
- [x] Veri çekme (yfinance, ccxt)
- [x] Göstergeler ve puanlama (ağırlıklar rule_weights tablosunda)
- [x] Bütçe dağıtımı, lot ve stop hesabı
- [x] Sonuç ölçme (signal_outcomes)
- [x] Telegram bildirimi
- [x] GitHub Actions zamanlaması

## Bekleyen kontroller (Faz 1 doğrulama)
- [ ] bist, crypto, evaluate workflow'ları elle çalıştırıldı, üçü de yeşil
- [ ] Telegram mesajı geldi, lot ve tutarlar mantıklı
- [ ] Neon'da price_history dolu, signals.indicators_snapshot değerlerle dolu,
      run_logs kayıtları var
- [ ] Aynı workflow art arda iki kez çalıştırıldı, çift kayıt oluşmadı

## Faz 1.5: Güvenilirlik katmanı ✅
- [x] healthchecks.io: her çalışma sonunda ping, gelmezse uyarı
- [x] Veri doğrulama: sıfır/boş/negatif fiyat, güncel tarih kontrolü
- [x] BIST %10 kontrolü: daha büyük sıçrama = veri hatası veya
      bedelsiz/bölünme, sinyal dışı
- [x] Sadece kapanmış mum kullanımı
- [x] Binance - BtcTurk fiyat karşılaştırması (%1 üstü fark uyarısı)
- [x] Unique kısıtlar ile çift kayıt önleme
- [x] pytest testleri (puanlama, bütçe, lot, doğrulama)
- [x] ruff + otomatik test (geçmezse tarama çalışmaz)
- [x] Telegram mesajına sistem sağlık özeti

## Faz 2: Portföy + gölge portföy
- [ ] Gerçek portföy (Telegram komutlarıyla ekle/sat)
- [ ] Gölge portföy ("alsaydım ne olurdu")
- [ ] Kıyas: BIST 100, mevduat (TCMB EVDS), dolar, altın
- [ ] Rastgele kıyas portföyü (her öneride aynı evrenden rastgele 5)
- [ ] Haftalık karne (pazar): tutma oranı, ortalama getiri,
      kıyas ve rastgele seçime göre durum, en kötü öneri
- [ ] Haftalık pg_dump yedeği
- [ ] Sentry (isteğe bağlı)

## Faz 3: Öğrenme
- [ ] Geriye dönük test (backtesting.py / vectorbt)
- [ ] Komisyon ve alış-satış farkı dahil
- [ ] Hayatta kalan yanılgısı notu (bugünkü endeks listesiyle test)
- [ ] rule_weights otomatik güncelleme
      (en az 50-100 tamamlanmış sonuç olmadan değişmesin)
- [ ] Eğitim/test verisi ayrımı, aşırı uyum kontrolü

## Faz 4: Panel + model
- [ ] Streamlit panel
- [ ] scikit-learn / LightGBM modeli

## Kullanım kuralı
- İlk 4-8 hafta gerçek para yok, sadece izleme
- Öneriler yatırım tavsiyesi değildir, son karar her zaman bende