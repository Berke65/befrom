## Faz 1 doğrulama
- [x] bist workflow'u yeşil, Telegram mesajı ve sinyal kaydı doğru
- [x] Çift kayıt koruması (aynı gün ikinci çalışmada sinyal tekrarlanmadı)
- [ ] crypto: GitHub runner'ları ABD'de, Binance 451 veriyor, BtcTurk
      INVALID_REQUEST_ERROR. Çözüm: Binance data-api → BtcTurk doğrudan API
      → CoinGecko sırası + diagnose_sources.yml
- [ ] evaluate workflow'u yeşil
- [ ] Neon tablolarını kontrol

## Faz 2A: Etkileşim (onaylandı)
- [x] Cloudflare Worker: Telegram webhook, butonlara anında cevap,
      direkt Neon'a yazar. Ağır işler GitHub'da kalır.
- [x] Her sinyal butonlu soru: [✅ Aldım] [✏️ Farklı aldım] [❌ Almadım]
  - Aldım: önerilen fiyat/miktarla portföye eklenir, nakit düşer, stop takibi
  - Farklı aldım: bot "Kaç lot, hangi fiyattan?" diye sorar
  - Almadım: kaçırılanlara düşer
  - Cevapsız: ertesi gün bir hatırlatma, 3 gün sonra "cevapsız"
- [ ] Karar ne olursa olsun her sinyal gölge portföyde o günkü fiyatla
      takip edilir, karar sadece etiket
- [x] Portföy kararlardan otomatik oluşur, elle işlem ve satış da mümkün
- [x] Sabit alt menü: 📊 Portföyüm | 👻 Kaçırdıklarım | 📈 Karne | ➕ İşlem ekle

## Faz 2B: Takip ve kıyas (onaylandı)
- [ ] Gölge portföy
- [ ] Kaçırdıklarım listesi: "alsaydın şu an +X TL (%Y)", stop olur muydu,
      toplam kaçırılan getiri
- [ ] Sinyal detayı: giriş, bugün, en yüksek/en düşük, stop durumu,
      BIST 100 ve mevduat kıyası
- [ ] Kıyaslar: BIST 100, mevduat (TCMB EVDS), dolar, gram altın,
      rastgele seçim
- [ ] Haftalık karne + "senin seçimlerin vs sistem" (aldıkların vs almadıkların)
- [ ] Stop uyarıları butonlu: [Sattım] [Tutuyorum]
- [ ] Bütçeyi varlık sınıflarına böl (hisse %60, kripto %25, gümüş %15)
- [ ] Gümüş dinamik eşik: tatil boşluğunda gün sayısına göre değerlendir,
      sabit %8 yerine 20 günlük oynaklığa göre eşik

## Faz 2C: Güvenlik ağı
- [ ] Haftalık şifreli pg_dump yedeği

## Faz 3: Öğrenme
- [ ] Piyasadan öğrenme: tüm sinyallerin sonuçlarıyla kural ağırlıkları
      (kullanıcının kararları bu hesabı etkilemez)
- [ ] Geriye dönük test, komisyon dahil, hayatta kalan yanılgısı notu
- [ ] En az 50-100 tamamlanmış sonuç olmadan ağırlık değişmez
- [ ] Sonra: kullanıcıdan öğrenme (tercihlere göre sıralama)

## Faz 4: Panel
- [ ] Telegram Mini App (Cloudflare'de ücretsiz), Streamlit yerine

## Teknik notlar
- Worker tetik anahtarı GitHub'da `WORKER_GITHUB_TOKEN`. Deploy bu değeri
  Worker'a `GITHUB_DISPATCH_TOKEN` olarak yükler, değer loga yazılmaz.
  Yenilemek: GitHub secret'ını güncelle, deploy_worker işini elle tekrar çalıştır.
- pandas-ta beta, sorun çıkarsa göstergeleri kendi koduna taşı
- GitHub runner'ları ABD'de: konum kısıtlı API'leri yerelde değil
  Actions'ta test et

  - [ ] CoinGecko ile çapraz kontrolde eşik %3 olsun (ortalama fiyat ve farklı
      saat damgası yüzünden). Binance-BtcTurk kıyası %1'de kalsın.