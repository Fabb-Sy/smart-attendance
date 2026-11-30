# Smart Attendance

Dashboard absensi RFID untuk ESP32 dan MFRC522. Server menggunakan Python dan SQLite bawaan. Dashboard berjalan di browser tanpa CDN atau layanan Google.

## Jalankan di komputer atau HP Android

Di Android, pasang Python dari Termux dengan `pkg install python`. Dari folder proyek, jalankan:

```sh
python3 app.py
```

Buka `http://127.0.0.1:8080` di browser pada perangkat yang menjalankan server. Di tab **Kartu RFID**, masukkan nama, NIM, dan UID heksadesimal kartu. Tab **Absensi** menampilkan ringkasan per tanggal WIB, riwayat tap yang dapat dicari, dan ekspor CSV sesuai filter. Gunakan **Tampilkan** untuk memuat ulang riwayat setelah kartu ditap.

## Hubungkan ESP32 lewat Wi-Fi

Hubungkan perangkat server dan ESP32 ke Wi-Fi yang sama. Isi kata sandi admin dan kunci perangkat sendiri sebelum menjalankan perintah ini di shell Bash:

```sh
read -rsp 'Kata sandi admin: ' admin_password; echo
read -rsp 'Kunci perangkat: ' device_scan_key; echo
HOST=0.0.0.0 ADMIN_PASSWORD="$admin_password" SCAN_KEY="$device_scan_key" python3 app.py
```

Dashboard dapat dibuka lewat `http://IP-SERVER:8080`. Masuk dengan nama pengguna `admin` dan kata sandi tadi. Gunakan jaringan lokal tepercaya karena koneksi HTTP ini tidak terenkripsi. Biarkan sesi Termux tetap berjalan selama absensi.

ESP32 mengirim `GET /api/scan?uid=0463487A2D1790` ke alamat yang sama dengan header `X-Scan-Key` berisi kunci perangkat. Dengan Arduino `HTTPClient`, panggil `addHeader("X-Scan-Key", scanKey)` sebelum `GET()`.

Kartu terdaftar menghasilkan HTTP 200:

```json
{"ok":true,"nama":"Nama Peserta","status":"MASUK","waktu":"08:15:22"}
```

UID yang valid tetapi belum terdaftar menghasilkan HTTP 404 dengan `{"ok":false,"pesan":"UID Tidak Terdaftar"}`. Tambahkan `&status=KELUAR` jika perangkat secara eksplisit mencatat keluar. Setiap tap yang diterima menghasilkan satu log.

## Penyimpanan

Data tersimpan di `data/attendance.sqlite3` dan diabaikan oleh Git. Hentikan server sebelum menyalin berkas database untuk cadangan. Gunakan `ATTENDANCE_DB` jika ingin menentukan lokasi database lain atau `PORT` untuk mengganti port.

## Impor peserta dari CSV

Siapkan berkas CSV UTF-8 dengan kolom `nim,nama`. Contoh format dengan data fiktif:

```csv
nim,nama
00001,Peserta Contoh
```

Jalankan `python3 app.py --import-students data/mahasiswa.csv`. NIM yang sudah ada dilewati agar data peserta dan kartu yang sudah terpasang tetap utuh. Simpan CSV berisi data mahasiswa di folder `data/`, yang diabaikan oleh Git.

Di tab **Kartu RFID**, tekan **Pasang kartu** pada peserta yang sesuai dan masukkan UID yang terbaca di ESP32. Satu UID hanya dapat dipasangkan ke satu peserta. Gunakan kartu yang terbaca konsisten oleh reader, seperti kartu/tags MIFARE yang kompatibel.
