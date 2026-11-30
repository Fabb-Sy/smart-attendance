import argparse
import base64
import csv
import hmac
import io
import json
import os
import re
import sqlite3
from contextlib import closing
from datetime import date, datetime, timezone, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent
DB = Path(os.environ.get("ATTENDANCE_DB", ROOT / "data" / "attendance.sqlite3"))
LOCAL = timezone(timedelta(hours=7))
PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
SCAN_KEY = os.environ.get("SCAN_KEY", "")
HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8080"))
ASSETS = {"/": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
          "/app.js": ("app.js", "text/javascript")}


def connect():
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


USERS_SCHEMA = """(
    id INTEGER PRIMARY KEY,
    rfid_uid TEXT UNIQUE,
    nim TEXT NOT NULL UNIQUE,
    nama TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
)"""


def initialize():
    DB.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect()) as db:
        db.execute("PRAGMA journal_mode = WAL")
        db.execute("PRAGMA foreign_keys = OFF")
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS users " + USERS_SCHEMA)
            columns = db.execute("PRAGMA table_info(users)").fetchall()
            if any(col["name"] == "rfid_uid" and col["notnull"] for col in columns):
                db.execute("CREATE TABLE users_new " + USERS_SCHEMA)
                db.execute("""
                    INSERT INTO users_new(id, rfid_uid, nim, nama, created_at)
                    SELECT id, rfid_uid, nim, nama, created_at FROM users
                """)
                db.execute("DROP TABLE users")
                db.execute("ALTER TABLE users_new RENAME TO users")
                if db.execute("PRAGMA foreign_key_check").fetchone():
                    raise sqlite3.IntegrityError("Relasi database tidak valid")
            db.execute("""
            CREATE TABLE IF NOT EXISTS attendance_logs (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id),
                status TEXT NOT NULL DEFAULT 'MASUK' CHECK(status IN ('MASUK', 'KELUAR')),
                scanned_at TEXT NOT NULL
            )
            """)
            db.execute("CREATE INDEX IF NOT EXISTS idx_logs_time ON attendance_logs(scanned_at, id)")


def import_students(path):
    with path.open(encoding="utf-8-sig", newline="") as source, closing(connect()) as db, db:
        reader = csv.DictReader(source, strict=True)
        if reader.fieldnames is None or sorted(reader.fieldnames) != ["nama", "nim"]:
            raise ValueError("Header CSV harus berisi nim dan nama")
        added = skipped = 0
        for row in reader:
            nim, nama = (row[key].strip() if row[key] else "" for key in ("nim", "nama"))
            if None in row or not re.fullmatch(r"[0-9]{1,20}", nim) or not 1 <= len(nama) <= 100:
                raise ValueError(f"Data tidak valid di baris {reader.line_num}")
            result = db.execute(
                "INSERT INTO users(nim, nama) VALUES (?, ?) ON CONFLICT(nim) DO NOTHING",
                (nim, nama),
            )
            added += result.rowcount
            skipped += 1 - result.rowcount
    return added, skipped


def valid_uid(uid):
    return re.fullmatch(r"(?:[0-9A-F]{2}){1,16}", uid)


def workbook_cell(value):
    if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


class Handler(BaseHTTPRequestHandler):
    def log_request(self, code="-", size="-"):
        self.log_message("%s %s %s", self.command, urlsplit(self.path).path, code)

    def send(self, body, kind, code=200, headers=()):
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; form-action 'self'")
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def json(self, payload, code=200, headers=()):
        self.send(json.dumps(payload, ensure_ascii=False).encode(), "application/json", code, headers)

    def error(self, message, code=400):
        self.json({"ok": False, "pesan": message}, code)

    def authorize(self):
        token = base64.b64encode(f"admin:{PASSWORD}".encode()).decode()
        actual = self.headers.get("Authorization", "").encode()
        if not PASSWORD or hmac.compare_digest(actual, f"Basic {token}".encode()):
            return True
        self.json({"ok": False, "pesan": "Login admin diperlukan"}, 401,
                  [("WWW-Authenticate", 'Basic realm="Smart Attendance", charset="UTF-8"')])
        return False

    def do_GET(self):
        url = urlsplit(self.path)
        params = {key: values[0] for key, values in parse_qs(url.query).items()}
        if url.path == "/api/scan":
            return self.scan(params)
        if not self.authorize():
            return
        if url.path in ASSETS:
            filename, kind = ASSETS[url.path]
            return self.send((ROOT / "static" / filename).read_bytes(), kind)
        if url.path == "/api/users":
            with closing(connect()) as db:
                rows = db.execute("SELECT id, nama, nim, rfid_uid FROM users ORDER BY nama, id").fetchall()
            return self.json({"users": [dict(row) for row in rows]})
        if url.path in ("/api/logs", "/api/export"):
            return self.logs(params, export=url.path == "/api/export")
        self.error("Halaman tidak ditemukan", 404)

    def do_POST(self):
        path = urlsplit(self.path).path
        if path not in ("/api/users", "/api/users/card"):
            return self.error("Halaman tidak ditemukan", 404)
        if not self.authorize():
            return
        if self.headers.get_content_type() != "application/json":
            return self.error("Gunakan application/json", 415)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4096:
                return self.error("Ukuran data tidak valid")
            data = json.loads(self.rfile.read(size))
            nim = data["nim"].strip()
            uid = data["rfid_uid"].strip().upper()
            nama = data["nama"].strip() if path == "/api/users" else ""
        except (ValueError, TypeError, KeyError, AttributeError):
            return self.error("Data pengguna tidak valid")
        if not 1 <= len(nim) <= 20 or not valid_uid(uid):
            return self.error("Isi NIM dan UID heksadesimal yang valid")
        if path == "/api/users/card":
            return self.pair_card(nim, uid)
        if not 1 <= len(nama) <= 100:
            return self.error("Isi nama yang valid")
        try:
            with closing(connect()) as db, db:
                db.execute("INSERT INTO users(nama, nim, rfid_uid) VALUES (?, ?, ?)", (nama, nim, uid))
        except sqlite3.IntegrityError:
            return self.error("NIM atau UID sudah terdaftar", 409)
        self.json({"ok": True}, 201)

    def pair_card(self, nim, uid):
        try:
            with closing(connect()) as db, db:
                updated = db.execute(
                    "UPDATE users SET rfid_uid = ? WHERE nim = ? AND rfid_uid IS NULL",
                    (uid, nim),
                ).rowcount
                user = db.execute("SELECT rfid_uid FROM users WHERE nim = ?", (nim,)).fetchone()
        except sqlite3.IntegrityError:
            return self.error("UID sudah terdaftar", 409)
        if user is None:
            return self.error("NIM tidak ditemukan", 404)
        if not updated and user["rfid_uid"] != uid:
            return self.error("Peserta sudah memiliki kartu", 409)
        self.json({"ok": True})

    def scan(self, params):
        if self.headers.get("Sec-Fetch-Site") == "cross-site":
            return self.error("Akses ditolak", 403)
        if SCAN_KEY and not hmac.compare_digest(
            self.headers.get("X-Scan-Key", "").encode(), SCAN_KEY.encode()
        ):
            return self.error("Kunci perangkat tidak valid", 401)
        uid = params.get("uid", "").strip().upper()
        status = params.get("status", "MASUK").upper()
        if not valid_uid(uid) or status not in ("MASUK", "KELUAR"):
            return self.error("UID atau status tidak valid")
        with closing(connect()) as db, db:
            user = db.execute("SELECT id, nama FROM users WHERE rfid_uid = ?", (uid,)).fetchone()
            if user is None:
                return self.error("UID Tidak Terdaftar", 404)
            now = datetime.now(LOCAL)
            db.execute(
                "INSERT INTO attendance_logs(user_id, status, scanned_at) VALUES (?, ?, ?)",
                (user["id"], status, now.isoformat(timespec="seconds")),
            )
        self.json({"ok": True, "nama": user["nama"], "status": status, "waktu": now.strftime("%H:%M:%S")})

    def logs(self, params, export):
        day = params.get("date", datetime.now(LOCAL).date().isoformat())
        try:
            day = date.fromisoformat(day).isoformat()
            page = int(params.get("page", "1"))
            if not 1 <= page <= 1000000:
                raise ValueError
        except ValueError:
            return self.error("Tanggal atau halaman tidak valid")
        search = params.get("q", "").strip()[:100]
        joins = "FROM attendance_logs l JOIN users u ON u.id = l.user_id"
        where = "WHERE l.scanned_at >= ? AND l.scanned_at < ?"
        start = datetime.fromisoformat(day).replace(tzinfo=LOCAL)
        try:
            end = start + timedelta(days=1)
        except OverflowError:
            return self.error("Tanggal tidak valid")
        bounds = (start.isoformat(), end.isoformat())
        filtered = where + " AND (instr(lower(u.nama), lower(?)) OR instr(u.nim, ?))"
        values = (*bounds, search, search)
        query = f"SELECT u.nama, u.nim, l.status, l.scanned_at {joins} {filtered} ORDER BY l.scanned_at DESC, l.id DESC"
        with closing(connect()) as db, db:
            db.execute("BEGIN")
            if export:
                output = io.StringIO(newline="")
                writer = csv.writer(output)
                writer.writerow(("Nama", "NIM", "Status", "Waktu (WIB)"))
                for row in db.execute(query, values):
                    writer.writerow(workbook_cell(value) for value in row)
                return self.send(output.getvalue().encode("utf-8-sig"), "text/csv",
                                 headers=[("Content-Disposition", f'attachment; filename="absensi-{day}.csv"')])
            stats = dict(db.execute(f"""
                SELECT count(DISTINCT CASE WHEN l.status = 'MASUK' THEN l.user_id END) AS hadir,
                       count(CASE WHEN l.status = 'MASUK' THEN 1 END) AS masuk,
                       count(CASE WHEN l.status = 'KELUAR' THEN 1 END) AS keluar
                FROM attendance_logs l {where}
            """, bounds).fetchone())
            total = db.execute(f"SELECT count(*) {joins} {filtered}", values).fetchone()[0]
            rows = db.execute(query + " LIMIT 25 OFFSET ?", (*values, (page - 1) * 25)).fetchall()
        self.json({"logs": [dict(row) for row in rows], "stats": stats, "total": total})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Smart Attendance")
    parser.add_argument("--import-students", type=Path, metavar="CSV")
    args = parser.parse_args()
    if args.import_students:
        initialize()
        try:
            added, skipped = import_students(args.import_students)
        except (OSError, ValueError, csv.Error) as error:
            parser.exit(1, f"Gagal impor: {error}\n")
        print(f"{added} peserta ditambahkan, {skipped} NIM sudah ada.")
        raise SystemExit(0)
    if HOST != "127.0.0.1" and not (PASSWORD and SCAN_KEY):
        raise SystemExit("Set ADMIN_PASSWORD dan SCAN_KEY untuk akses jaringan.")
    initialize()
    with ThreadingHTTPServer((HOST, PORT), Handler) as server:
        print(f"Smart Attendance berjalan di http://{HOST}:{PORT}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
