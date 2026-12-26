BLASTKITA — BUILD UNTUK RAILWAY + WINDOWS LOCAL

RAILWAY DEPLOYMENT
1. Push seluruh source code ini ke repository GitHub (Private disarankan).
2. Di Railway, hubungkan service aplikasi ke repository tersebut.
3. Tambahkan PostgreSQL service pada project yang sama.
4. Pada service aplikasi > Variables, pastikan DATABASE_URL memakai reference:
   ${{Postgres.DATABASE_URL}}
   (sesuaikan nama service jika bukan "Postgres").
5. Tambahkan Variables berikut pada service aplikasi:
   SECRET_KEY = random secret panjang minimal 32 karakter
   API_ID = Telegram API ID 
   API_HASH = Telegram API Hash
   ADMIN_EMAIL = email yang akan didaftarkan sebagai admin
   SESSIONS_DIR = /data/sessions
   COOKIE_SECURE = 1
6. Buat Railway Volume pada service aplikasi dan mount ke /data.
   Ini WAJIB agar file sesi Telethon tetap ada saat container restart/deploy.
7. Deploy. Procfile menjalankan Gunicorn dengan satu worker dan beberapa thread.
8. Daftarkan akun website menggunakan email yang sama persis dengan ADMIN_EMAIL.

PENTING TENTANG DATA
- Jika DATABASE_URL tersedia, aplikasi menggunakan PostgreSQL.
- Jika DATABASE_URL tidak tersedia, aplikasi lokal menggunakan SQLite di database/.
- Akun, saldo, referral, riwayat blast, pengaturan, dan withdraw tersimpan di PostgreSQL saat online.
- Sesi login Telegram tersimpan sebagai file di SESSIONS_DIR; Railway Volume diperlukan agar tidak hilang.
- Jangan upload .env, database/, sessions/, venv/, atau file *.session ke GitHub.
- Jangan pernah membagikan DATABASE_URL, API_HASH, SECRET_KEY, OTP, password 2FA, atau file sesi.

WINDOWS LOCAL
1. Salin .env.example menjadi .env.
2. Isi SECRET_KEY, API_ID, API_HASH, dan ADMIN_EMAIL.
3. Jalankan start.bat.
4. Buka http://127.0.0.1:5000.

CATATAN OPERASIONAL & KEAMANAN
- Kode ini menggunakan satu proses Gunicorn agar thread kampanye tidak digandakan oleh banyak worker.
- Pekerjaan yang sedang berjalan akan berhenti saat service restart; periksa riwayat setelah deploy.
- Pastikan Blast hanya dilakukan pada grup yang dikelola dan mengizinkan pesan. Aplikasi tidak mencoba melewati FloodWait atau pembatasan Telegram.
- Untuk penggunaan produksi skala besar, pisahkan worker antrean dari web, tambahkan CSRF/rate limiting/verifikasi email, serta backup PostgreSQL rutin.
- Database PostgreSQL baru tidak otomatis berisi data SQLite lokal. Jika ada data lokal yang ingin dipindahkan, lakukan migrasi terpisah setelah backup.
