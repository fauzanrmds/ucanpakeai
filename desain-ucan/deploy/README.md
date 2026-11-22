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
