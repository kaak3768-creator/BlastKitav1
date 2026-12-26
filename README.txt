BLASTKITA WEBSITE - UI UPDATE

1. Tutup server BlastKita yang sedang berjalan (Ctrl+C di CMD).
2. Buat salinan/backup folder BlastKita lama terlebih dahulu.
3. Ekstrak folder BlastKita dari ZIP update ini.
4. Salin file .env lama kamu ke folder BlastKita hasil update. Jangan kirim .env ke siapa pun.
5. Jangan hapus folder database atau sessions lama; salin keduanya dari folder lama jika tidak ikut terbawa.
6. Jalankan start.bat.
7. Buka http://127.0.0.1:5000.

ADMIN:
- Daftar/login menggunakan email yang sama dengan ADMIN_EMAIL di .env.
- Buka menu Admin.
- Isi dan simpan teks broadcast resmi di bagian Pengaturan teks broadcast.
- Hanya admin yang dapat mengubah teks ini.

PENGGUNA:
- Halaman Broadcast hanya menampilkan teks resmi dari admin.
- Pengguna tidak dapat menulis atau mengedit isi pesan broadcast.
- Pengguna hanya memilih jumlah putaran dan jeda yang tersedia.

FITUR:
- Tema putih responsif, termasuk halaman admin.
- Navigasi desktop dan navigasi bawah untuk layar HP.
- Dashboard, akun Telegram, broadcast, wallet/withdraw, referral, dan profil.
- Admin mengatur teks broadcast resmi serta memproses withdraw.
- Perubahan teks admin hanya berlaku untuk kampanye baru; kampanye lama menyimpan snapshot pesan yang dipakai saat dibuat.

PENTING:
- Backup folder database dan sessions sebelum mengganti file.
- Pertahankan file .env lama; jangan gunakan .env.example untuk menimpa .env.
- Jangan bagikan .env, API_HASH, kode login, password 2FA, atau folder sessions.
- Gunakan HTTPS saat website dipublikasikan.
- Tambahkan proteksi CSRF, rate limiting, verifikasi email, backup database, dan worker terpisah sebelum produksi.
- Broadcast hanya untuk grup yang kamu kelola dan yang mengizinkan pesan. Hormati aturan Telegram dan FloodWait.


Pembaruan UI dan withdraw (build 26-12-2026):
- Menu Wallet diubah menjadi Withdraw dan Akun Telegram menjadi Perangkat saya.
- Nominal withdraw berupa pilihan kotak; biaya admin Rp1.000 ditambahkan ke total saldo yang ditahan/dipotong.
- Referral default Rp2.500; syarat referral tetap 5 valid.
- Zona waktu dashboard menggunakan UTC+7 agar tidak bergantung pada database zona waktu Windows.
- Sebelum menjalankan versi ini, backup database/ dan sessions/ serta salin .env lama. Jangan hapus data lama.

CATATAN: Ini build pembaruan awal, belum merupakan rilis final seluruh rancangan. Pengaturan admin untuk jumlah putaran dan integrasi pemilihan mode langsung di halaman Perangkat saya masih perlu penyelesaian/pengujian lanjutan.
