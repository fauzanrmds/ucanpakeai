# PRD — Web personal brand Ucan

Versi 1.1 · 22 November 2026 · Prototipe lokal  
Nama kerja: **Ucan Pake AI**. Kanal penjualan yang dipilih: **Lynk.id**.

## Tujuan dan pengunjung

Web ini ditujukan untuk orang kantoran dan analis pemula yang ingin memakai AI untuk kerja data sehari-hari. Setelah datang dari konten Ucan, pengunjung bisa mengenal Ucan lewat catatan singkat tentang pekerjaannya, menonton cara Ucan memeriksa hasil AI, lalu mencari e-book atau paket belajar yang relevan. Pengunjung yang sudah tahu produk yang dicari bisa langsung membuka Rak Digital dari navbar.

## Pengalaman versi pertama

| Bagian | Perilaku yang diinginkan | Kondisi prototipe |
| --- | --- | --- |
| Beranda | Perkenalkan Ucan lewat prinsip kerja dan catatan “Di meja kerja gue”. Beri pilihan untuk menonton video atau membuka rak. | Sudah ada kartu perkenalan dengan ilustrasi Ucan. |
| Showcase video | Satu video pengantar dan lima video pendek dengan kontrol putar dan subtitle Indonesia. Koleksi pendek bisa digeser lewat sentuhan, trackpad, atau tombol sebelumnya dan berikutnya. | Menggunakan video lokal dan poster dari storyboard Ucan. |
| Rak Digital | Tampilkan satu paket lengkap dan enam e-book satuan. Tiap kartu menautkan halaman detail melalui tombol “Lihat detail”. | Keenam buku memiliki mockup, cuplikan yang langsung terlihat, dan deskripsi lengkap. Harga jual berdampingan dengan harga asli bercoret merah serta badge Promo di atasnya. Angka mengikuti RISET-HARGA.md. |
| Detail produk | Setiap produk punya URL sendiri, deskripsi, tombol checkout, dan tombol kembali ke Rak Digital di beranda. | Tujuh halaman HTML di folder `produk/` bisa dibuka langsung. |
| Pembelian | Tombol “Checkout di Lynk.id” di halaman detail produk aktif membuka halaman produk yang sama di Lynk.id. Pembeli menyelesaikan pembayaran dan memperoleh akses file melalui Lynk.id. | Tujuh halaman menautkan checkout Lynk.id masing-masing. Transaksi pembelian perlu diuji sebelum launch. |
| Tentang Ucan | Jelaskan pengalaman di bidang data sejak 2019 dan alasan Ucan selalu mengecek hasil AI. | Sudah ada di halaman utama. |

## Desain dan konten

Gunakan bahasa Indonesia dengan gaya “gue/lo” dan contoh kerja yang bisa diikuti. Ambil karakter, tekstur kertas, warna krem, navy, teal, serta aksen jingga dari animasi Ucan. Gunakan kartu bersudut membulat untuk video dan produk. Tiga tautan navbar memakai latar navy dan teks putih saat disorot. Deretan video menyembunyikan scrollbar dengan tombol navigasi yang tetap terlihat.

## Tech stack

| Kebutuhan | Pilihan versi pertama | Penerapan |
| --- | --- | --- |
| Struktur dan katalog | HTML5 statis | Konten, kartu produk, tautan, serta profil Ucan ada di `index.html`. |
| Tampilan responsif | CSS, Grid, Flexbox, dan scroll snap | Gaya dasar di `base.css`, tema dan tata letak di `studio.css`. Browser menangani gestur geser. |
| Interaksi | JavaScript biasa | `carousel.js` menggeser koleksi dan mengatur tombol saat mencapai ujung. |
| Video | Pemutar HTML5, MP4, poster JPG, dan subtitle WebVTT | Pemutar memuat video saat dibutuhkan. Poster dan subtitle berada di `assets/`. |
| Checkout dan akses produk | Tautan produk Lynk.id | Akun penjual dan file jualan dikelola di Lynk.id. Aktivasi di web cukup dengan menautkan produk yang tepat. |
| Publikasi | Docker Compose, Caddy, Waitress, dan SQLite | Hosting dan domain publik belum dipilih. Versi lokal juga bisa dijalankan dengan launcher Windows. |

Katalog dan checkout tetap memakai HTML statis dan tautan Lynk.id. Dashboard memakai backend Python dan SQLite.

## Dashboard kunjungan lokal

Jalankan `python backend/server.py` dari folder desain-ucan. Buka website di `http://127.0.0.1:18770` dan login admin di `http://127.0.0.1:18770/admin`. Saat pertama kali menjalankan launcher, buat password di terminal. Alamat dashboard lama mengarahkan ke login. Sesi berlaku delapan jam dan bisa diakhiri dengan Keluar. Untuk mengganti password, hentikan server lalu jalankan `python backend/server.py --reset-password`. Server hanya mendengarkan loopback. Membuka HTML langsung dari disk tidak mencatat tampilan.

Beranda dan halaman detail mencatat jumlah permintaan halaman per tanggal WIB. Refresh juga dihitung. Laporan menyajikan total periode 7 atau 30 hari, tampilan hari ini, tampilan produk, tren harian, dan peringkat halaman. Database lokal disimpan di `backend/data/views.sqlite3` sebagai agregat tanggal dan halaman, tanpa identitas pengunjung.

Paket produksi untuk satu host Docker ada di [panduan deployment](deploy/README.md). Caddy menyajikan aset dan HTTPS. Waitress melayani katalog, analitik, dan login pada domain yang dikonfigurasi. SQLite memakai volume privat yang persisten; cookie sesi admin produksi memakai Secure, HttpOnly, dan SameSite=Strict.

## Mengaktifkan satu produk

1. Siapkan judul final, sampul, deskripsi singkat, harga, serta file atau tautan akses produk.
2. Buat produk di Lynk.id dan salin URL halaman produk tersebut.
3. Perbarui kartu dan halaman detailnya. Di halaman detail, ganti tombol checkout nonaktif dengan tautan berkelas `checkout` menuju URL produk Lynk.id dan perbarui status ketersediaannya. Produk lain boleh tetap menjadi placeholder.
4. Cocokkan judul, sampul, dan harga yang ditampilkan dengan halaman checkout. Uji pembelian dan pastikan file yang diterima sesuai dengan kartu yang dipilih.

## Kriteria penerimaan sebelum publikasi

- Dari HP dan desktop, tautan Video, Rak Digital, dan Tentang menuju bagian yang tepat. Fokus keyboard terlihat dan konten halaman tidak terpotong.
- Video pengantar dan kelima video pendek bisa diputar dari URL hosting. Subtitle Indonesia dapat dipilih. Koleksi dapat digeser hingga video terakhir dan kembali ke awal.
- Tujuh kartu tampil di rak. Ketujuh URL detail bisa dibuka langsung. Tombol kembali menuju rak di beranda. Checkout tetap nonaktif sampai URL Lynk.id produk tersedia. Setiap tombol aktif membuka produk Lynk.id yang benar.
- Untuk penjualan perdana, satu transaksi uji berhasil dari klik “Beli” sampai file bisa dibuka pembeli.

**Catatan rilis:** image edge membawa enam video untuk showcase. E-book jualan dan database admin berada di luar aset publik.
