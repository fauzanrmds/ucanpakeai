# Menayangkan web Ucan

Target paket ini satu server Linux dengan Docker Engine dan Compose, satu domain, dan disk persisten. Jalankan perintah dari folder yang berisi `compose.yaml`. Launcher Windows tetap untuk pemakaian lokal.

## Rilis pertama

1. Arahkan DNS domain ke server dan buka TCP 80 serta 443. Jika memakai record AAAA, pastikan IPv6 juga mencapai server.
2. Siapkan struktur sumber yang sama seperti workspace: `desain-ucan/` dan keenam MP4 di jalur `animasi/` yang tercantum pada Dockerfile. Hanya sumber web, aset publik dan materi promosi yang diperlukan. PDF jualan, sumber produksi video, dan database dari laptop tidak perlu dikirim. File `Dockerfile.dockerignore` membatasi konteks yang masuk ke build.
3. Buat file `.env` di samping `compose.yaml` berisi satu baris `UCAN_DOMAIN=nama-domain-lo.id`. Gunakan hostname sebenarnya, tanpa protokol atau path.
4. Bangun image dan buat password admin langsung lewat terminal server:

   ```sh
   docker compose build --pull
   docker compose run --rm app init-admin
   docker compose up -d
   docker compose logs --tail=50 edge app
   ```

5. Buka domain melalui HTTPS dan cek beranda, satu halaman produk, satu video, serta subtitle. Buka `/admin` untuk login. Coba logout lalu kunjungi `/admin/dashboard` untuk memastikan laporan kembali meminta login. HTTP diarahkan ke HTTPS oleh Caddy.

Caddy menangani domain dan sertifikat. Hanya Caddy yang menerbitkan port ke host. Waitress menjalankan aplikasi sebagai pengguna non-root di jaringan Docker. Database admin dan statistik dibuat di volume `analytics`; sertifikat disimpan di volume terpisah. Aset yang dapat diakses Caddy terbatas pada folder publik dalam image edge. Harga, katalog, dan tautan checkout dikelola di HTML. Produk dengan checkout nonaktif tetap membutuhkan URL Lynk.id sebelum bisa dijual.

## Pemeliharaan

- **Update:** jalankan `docker compose build --pull` lalu `docker compose up -d`. Satu proses aplikasi melayani beberapa thread dan menyimpan sesi admin di memori. Restart mengakhiri sesi dan mempertahankan data kunjungan. Pertahankan satu replika untuk konfigurasi ini.
- **Ganti password:** jalankan `docker compose stop app`, `docker compose run --rm app reset-password`, lalu `docker compose up -d app`.
- **Backup:** simpan snapshot volume atau backup SQLite yang konsisten ke penyimpanan privat terpisah. Backup juga memuat hash password. Pertahankan nama proyek Compose dan volume saat update; perintah `docker compose down -v` menghapus volume termasuk database.
- **Sebelum menerima pembayaran:** cocokkan harga dan tautan produk dengan Lynk.id lalu uji satu transaksi sampai file dapat dibuka pembeli.
## Storefront dan admin di Vercel

Storefront diterbitkan dari `vercel-public`. Function Python `api/site.py` melayani login dan laporan di `/admin`, jumlah tampilan halaman, dan pengalihan checkout. Sertakan modul backend `production.py`, `server.py`, `owner.py`, serta template `login.html` dan `owner-dashboard.html` sebagai sumber privat function. Simpan database laptop dan e-book berbayar di luar paket deploy.

Coba build dari root repository:

```sh
node desain-ucan/deploy/build-vercel.mjs
```

Untuk project yang sudah memiliki deployment pertama, jalankan dari root yang sama:

```sh
npx vercel login
npx vercel link
npx vercel deploy --environment preview
```

Pada environment Production, sambungkan database Upstash for Redis dengan `KV_REST_API_URL` dan `KV_REST_API_TOKEN`. Simpan verifier admin sebagai variabel sensitif `UCAN_ADMIN_VERIFIER` dalam format `saltHex.verifierHex` dari konfigurasi scrypt di `owner.py`. Saat mengganti password, perbarui verifier, hapus sesi `ucan:session` di Redis, lalu redeploy Production. Host admin yang diizinkan adalah `ucanpakeai.com` dan `ucanpakeai.vercel.app`.

Pada production, browser mengirim satu event saat beranda atau halaman produk dimuat. Route checkout mencatat klik dan mengarahkan pembeli ke Lynk.id. Redis menyimpan agregat per hari WIB. Preview menggunakan tautan Lynk.id langsung.

## Tampilan, mode gelap, dan versi Inggris

Halaman publik memakai `site.css` dan `theme.js` (mode terang/gelap). Halaman admin tetap memakai `base.css` dan `studio.css`.

Yang diedit cuma halaman Indonesia. Versi Inggris di `/en/` dibuat otomatis dari halaman itu ditambah kamus `i18n/en.json`, baik saat build Vercel maupun di laptop:

```sh
node desain-ucan/tools/build-en.mjs            # tulis desain-ucan/en/ buat dilihat di laptop
node desain-ucan/tools/build-en.mjs --missing  # daftar teks yang belum ada terjemahannya
```

Teks baru yang belum ada di kamus tampil dalam bahasa Indonesia di halaman Inggris dan disebut di log build. Kunjungan dan klik checkout dari `/en/` dihitung ke produk yang sama.

## Voice Intelligence di `/admin/voice`

Modul ini memantau voice ElevenLabs di Voice Library dan pendapatannya. Halaman, data, impor CSV, dan pengaturan memakai login admin yang sama. Semua data tersimpan di Redis yang sama dengan awalan `ucan:vi:`, tanpa tanggal kedaluwarsa.

**Environment Production di Vercel**

- `ELEVENLABS_API_KEY`: key dengan izin baca Voice Library. Pagination `GET /v1/shared-voices` wajib login, jadi key ini dipakai server saja.
- `CRON_SECRET`: string acak minimal 32 karakter, misalnya dari `python -c "import secrets; print(secrets.token_urlsafe(48))"`. Endpoint `/cron/voice` hanya jalan dengan header `Authorization: Bearer <CRON_SECRET>`.

**Jadwal tiap 30 menit**

Pemicu utama ada di cron-job.org karena jadwal GitHub Actions sering telat atau terlewat. Pasang dua job dengan metode POST dan header `Authorization: Bearer <CRON_SECRET>`: `https://ucanpakeai.com/cron/voice` tiap 30 menit, dan `https://ucanpakeai.com/cron/market?start=1&budget=22` tiap 5 menit pada jam 23, 00, dan 01 WIB. `budget=22` menjaga balasan di bawah batas 30 detik cron-job.org; tiap panggilan melanjutkan pemindaian yang sedang jalan, dan pemindaian baru baru dimulai kalau yang terakhir selesai lebih dari 20 jam lalu. Workflow GitHub di bawah tetap jadi cadangan.

Workflow `.github/workflows/voice-snapshot.yml` memanggil `https://ucanpakeai.com/cron/voice` tiap 30 menit. Simpan nilai `CRON_SECRET` yang sama sebagai secret repository GitHub bernama `VOICE_CRON_SECRET`, lalu push workflow ke `main`. Jalankan sekali lewat tab Actions → Voice snapshot → Run workflow untuk menguji. Jadwal GitHub bisa telat beberapa menit; snapshot menyimpan waktu aslinya. Kalau project Vercel memakai paket Pro, Vercel Cron bisa memanggil path yang sama karena Vercel mengirim header `Authorization: Bearer $CRON_SECRET` sendiri. Paket Hobby membatasi Cron Vercel ke sekali sehari.

Satu kali sinkronisasi memindai urutan `trending` bahasa `id` per 100 voice sampai voice utama ketemu, maksimal 30 halaman (bisa diubah di Pengaturan). Snapshot yang lebih muda dari 10 menit membuat panggilan terjadwal dilewati. Tombol **Perbarui sekarang** dibatasi sekali per 5 menit. Kegagalan API dicatat di log sinkronisasi dan tidak menghapus riwayat.

**Pendapatan**

ElevenLabs belum menyediakan API resmi untuk earnings kreator, jadi data masuk lewat CSV dari dashboard ElevenLabs: Earnings, Characters, dan Requests “by voice ID, usage category and request source”. Impor ulang ekspor yang lebih baru menimpa angka per tanggal, kategori, dan sumber tanpa menggandakan. Hari terakhir dalam sebuah ekspor diberi label parsial sampai ekspor berikutnya mencakup hari itu.

**Kompetitor dan pasar (Fase 2)**

Watchlist kompetitor disimpan per voice ID di Pengaturan Redis dan ikut dipantau di tiap snapshot 30 menit, maksimal 20 voice. Snapshot pertama tiap 6 jam membaca top 500 sebagai data leaderboard sementara. Workflow `.github/workflows/market-snapshot.yml` memindai seluruh daftar trending sekali sehari jam 23.40 WIB lewat `/cron/market`. Satu panggilan berhenti sekitar 40 detik, jadi workflow memanggil ulang sampai statusnya `done`. Pakai secret `VOICE_CRON_SECRET` yang sama. Redis cuma menyimpan dua pemindaian penuh terakhir (`market:latest`, `market:prev`) plus statistik dan pergerakan harian, supaya muat di kuota gratis.

**Proyeksi dan payout**

Proyeksi pendapatan dihitung dari hari CSV yang lengkap: rata-rata 3/7/14/30 hari, EMA, tren linear 14 hari, dan skenario manual yang bisa diubah di dashboard. Tidak ada rentang keyakinan. Payout dicatat manual atau lewat CSV (kolom ada di template di dashboard). Nomor rekening ditolak; cukup nama bank.

**Notifikasi**

Aturan dicek setelah tiap snapshot, impor CSV earnings, dan perubahan status payout. Semua notifikasi tersimpan di tab Notifikasi. Untuk Telegram, buat bot lewat @BotFather, lalu isi `TELEGRAM_BOT_TOKEN` dan `TELEGRAM_CHAT_ID` di environment Production Vercel dan deploy ulang. Ringkasan harian keluar di snapshot pertama setelah 07.00 WIB, ringkasan mingguan tiap Senin.

**Tes**

Dari folder `desain-ucan`, jalankan `python backend/test_voice_intel.py` dan `python backend/test_voice_phase2.py`. Tes memakai Redis tiruan di memori dan respons Voice Library tiruan.
