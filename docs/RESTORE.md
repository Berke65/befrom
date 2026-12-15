# Yedekten geri yükleme rehberi

Bu rehber, haftalık yedeği bilgisayarına indirip Neon'da **boş** bir
veritabanına yüklemeyi adım adım anlatır. Komutlar Windows PowerShell içindir;
kopyala-yapıştır yapman yeterli. Sadece `BURAYA_...` yazan yerleri değiştir.

Gerekenler:
- GitHub hesabın (repoya erişimi olan)
- Neon hesabın
- Yedek parolası (`BACKUP_PASSPHRASE`, parola yöneticinde "befrom yedek parolası")

Canlı veritabanına hiçbir adımda dokunulmaz. Her şey yeni bir branch'teki
yeni, boş bir veritabanında olur.

---

## 1. Programları kur (bir kez)

1. **Gpg4win**: https://gpg4win.org/download.html → indir, kur (varsayılan
   seçenekler yeterli). Kurulumdan sonra PowerShell'i kapatıp yeniden aç.
2. **PostgreSQL 18 komut satırı araçları**:
   https://www.postgresql.org/download/windows/ → "Download the installer"
   → sürüm **18** → Windows x86-64. Kurulumda bileşen ekranında **sadece
   "Command Line Tools"** işaretli kalsın (Server, pgAdmin, Stack Builder
   işaretini kaldır).
3. Kontrol (PowerShell):

```powershell
gpg --version
& "C:\Program Files\PostgreSQL\18\bin\pg_restore.exe" --version
```

İkisi de sürüm yazdırmalı; ikincisi `pg_restore (PostgreSQL) 18.x` demeli.

## 2. Yedeği GitHub'dan indir

1. GitHub'da repoyu aç → üstte **Actions** → solda **Yedek**.
2. Yeşil tikli (başarılı) en son çalışmaya tıkla.
3. Sayfanın altında **Artifacts** bölümünde `befrom-YYYY-MM-DD.dump.gpg`
   adlı dosyaya tıkla; iner.
4. İndirilen dosya `.zip` ise üzerine sağ tık → **Tümünü ayıkla**. İçinden
   `befrom-YYYY-MM-DD.dump.gpg` çıkar.
5. Bu dosyayı `İndirilenler\befrom-yedek` klasörüne koy (klasörü sen oluştur).

## 3. Şifreyi çöz

PowerShell'de (tarihi kendi dosyanınkiyle değiştir):

```powershell
cd "$HOME\Downloads\befrom-yedek"
gpg --output befrom.dump --decrypt befrom-BURAYA_TARIH.dump.gpg
```

Parola penceresi açılır; yedek parolasını yapıştır. Bitince klasörde
`befrom.dump` oluşur. "Bad session key" görürsen parola yanlıştır.

## 4. Neon'da boş veritabanı hazırla

Neon'da yeni branch, ana veritabanının **kopyasıyla** gelir. Dolu bir
veritabanına yükleme çakışır, bu yüzden branch içinde **yeni, boş** bir
veritabanı açıyoruz.

1. https://console.neon.tech → befrom projesi.
2. Solda **Branches** → **New branch** → ad: `restore-BURAYA_TARIH`
   (ör. `restore-2026-12-20`) → **Create branch**.
3. Branch sayfasında **Databases** sekmesi (ya da soldaki **Databases**,
   üstte branch olarak yeni branch seçili olsun) → **New database**.
4. Database name: `befrom_restore`, Owner: mevcut sahip rolü (ör.
   `neondb_owner`) → **Create**.
5. Projenin ana sayfasında **Connect** düğmesi → açılan pencerede:
   - Branch: `restore-BURAYA_TARIH`
   - Database: `befrom_restore`
   - **Connection pooling kapalı** (Direct connection; adreste `-pooler`
     geçmemeli)
6. Gösterilen `postgresql://...` adresini **Copy** ile kopyala. Bu adres
   şifre içerir; kimseyle paylaşma, bir yere kaydetme.

## 5. Yedeği yükle

PowerShell'de (adresi tırnakların arasına yapıştır):

```powershell
$env:RESTORE_URL = "BURAYA_ADRES"
& "C:\Program Files\PostgreSQL\18\bin\pg_restore.exe" --no-owner --no-privileges --exit-on-error --dbname $env:RESTORE_URL befrom.dump
```

Hiçbir şey yazmadan bitmesi normaldir. Hata yazarsa durup hatayı not et.

## 6. Kontrol et

```powershell
& "C:\Program Files\PostgreSQL\18\bin\psql.exe" $env:RESTORE_URL -c "SELECT 'signals' AS tablo, count(*) FROM signals UNION ALL SELECT 'price_history', count(*) FROM price_history UNION ALL SELECT 'transactions', count(*) FROM transactions UNION ALL SELECT 'signal_decisions', count(*) FROM signal_decisions UNION ALL SELECT 'paper_positions', count(*) FROM paper_positions;"
```

Sayılar, GitHub'daki aynı yedek çalışmasının **Geri yükleme denemesi**
adımındaki "canlı" sayılarla aynı olmalı.

## 7. Temizlik

```powershell
Remove-Item befrom.dump
Remove-Item Env:\RESTORE_URL
```

`befrom.dump` şifresiz veridir; işin bitince sil. Deneme amaçlıysa Neon'da
`restore-...` branch'ini de sil (Branches → branch → **Delete**).

## 8. (Sadece gerçek felakette) Sistemi geri yüklenen veriye geçir

Canlı veritabanı kaybolduysa ve geri yüklenen veri doğruysa:

1. Neon **Connect** penceresinde aynı branch ve `befrom_restore` için bu kez
   **Connection pooling açık** adresi kopyala.
2. GitHub → repo → **Settings** → **Secrets and variables** → **Actions** →
   `DATABASE_URL` → **Update** → yeni adresi yapıştır → kaydet.
3. GitHub → **Actions** → **Worker** → **Run workflow** (main). Bu, Worker'a
   yeni adresi yükler ve şemayı kontrol eder.
4. Telegram botunda bir menü komutu dene; tarama bir sonraki slotta yeni
   veritabanıyla çalışır.
