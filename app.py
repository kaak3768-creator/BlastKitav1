
import asyncio
import os
import re
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timezone, timedelta
from functools import wraps
from pathlib import Path

from dotenv import load_dotenv
from flask import (
    Flask, abort, flash, redirect, render_template, request,
    session, url_for
)
from werkzeug.security import generate_password_hash, check_password_hash

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
DB_PATH = os.getenv("DATABASE_PATH", "database/blastkita.sqlite3")

if not os.path.isabs(DB_PATH):
    DB_PATH = str(BASE_DIR / DB_PATH)

SESSIONS_DIR = Path(
    os.getenv("SESSIONS_DIR", str(BASE_DIR / "sessions"))
)
SESSIONS_DIR.mkdir(parents=True, exist_ok=True)

if not DATABASE_URL:
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)

app = Flask(__name__)

SECRET_KEY = os.getenv("SECRET_KEY", "").strip()
if not SECRET_KEY:
    SECRET_KEY = "CHANGE_THIS_SECRET_KEY_BEFORE_DEPLOYING"
    app.logger.warning("SECRET_KEY belum diatur!")

app.secret_key = SECRET_KEY

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE", "0") == "1",
    PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 7,
)

ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "").strip().lower()

REWARD = int(os.getenv("REWARD_PER_MESSAGE", "650"))
REFERRAL_REWARD = int(os.getenv("REFERRAL_REWARD", "2500"))

WITHDRAW_FEE = 1000

WITHDRAW_OPTIONS = (
    50000, 100000, 150000, 200000,
    250000, 300000, 500000, 1000000
)

MAX_ROUNDS = 100000
MIN_WITHDRAW = int(os.getenv("MIN_WITHDRAW", "50000"))
MIN_REFERRALS = int(os.getenv("MIN_REFERRALS_WITHDRAW", "5"))

MIN_DELAY = 1
DEFAULT_DELAY = 5

DELAY_MODES = {
    "brutal": 1,
    "cepat": 5,
    "santai": 10,
    "aman": 15
}

ACTIVE = {}
ACTIVE_LOCK = threading.Lock()


# =========================================================
# DATABASE CONNECTION
# =========================================================

class PgConnection:

    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type:
                self.conn.rollback()
            else:
                self.conn.commit()
        finally:
            self.conn.close()

        return False

    def execute(self, sql, params=()):

        sql = sql.replace("BEGIN IMMEDIATE", "BEGIN")

        sql = sql.replace(
            "INSERT OR IGNORE INTO wallets(user_id)",
            "INSERT INTO wallets(user_id)"
        )

        sql = re.sub(
            r"MAX\s*\(\s*0\s*,\s*reserved\s*-\s*\?\s*\)",
            "GREATEST(0, reserved - ?)",
            sql,
            flags=re.IGNORECASE
        )

        sql = re.sub(
            r"MAX\s*\(\s*0\s*,\s*balance\s*-\s*\?\s*\)",
            "GREATEST(0, balance - ?)",
            sql,
            flags=re.IGNORECASE
        )

        sql = re.sub(r"\?", "%s", sql)

        cur = self.conn.cursor()
        cur.execute(sql, params)

        return cur


def db():

    if DATABASE_URL:

        try:
            import psycopg
            from psycopg.rows import dict_row

        except ImportError as exc:
            raise RuntimeError(
                "Driver PostgreSQL belum terpasang. "
                "Periksa requirements.txt."
            ) from exc

        conn = psycopg.connect(
            DATABASE_URL,
            row_factory=dict_row,
            connect_timeout=15
        )

        return PgConnection(conn)

    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row

    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")

    return conn


# =========================================================
# DATABASE INITIALIZATION
# =========================================================

def init_db():

    if DATABASE_URL:

        with db() as c:

            statements = [

                """
                CREATE TABLE IF NOT EXISTS users (
                    id BIGSERIAL PRIMARY KEY,
                    email TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    referral_code TEXT UNIQUE NOT NULL,
                    referred_by BIGINT,
                    is_admin INTEGER DEFAULT 0,
                    created DOUBLE PRECISION NOT NULL
                )
                """,

                """
                CREATE TABLE IF NOT EXISTS wallets (
                    user_id BIGINT PRIMARY KEY,
                    balance BIGINT DEFAULT 0,
                    reserved BIGINT DEFAULT 0,
                    sent BIGINT DEFAULT 0,
                    failed BIGINT DEFAULT 0
                )
                """,

                """
                CREATE TABLE IF NOT EXISTS referrals (
                    invitee_id BIGINT PRIMARY KEY,
                    referrer_id BIGINT NOT NULL,
                    created DOUBLE PRECISION NOT NULL
                )
                """,

                """
                CREATE TABLE IF NOT EXISTS campaigns (
                    id BIGSERIAL PRIMARY KEY,
                    user_id BIGINT NOT NULL,
                    message TEXT NOT NULL,
                    status TEXT NOT NULL,
                    rounds INTEGER NOT NULL,
                    current_round INTEGER DEFAULT 0,
                    success INTEGER DEFAULT 0,
                    failed INTEGER DEFAULT 0,
                    delay DOUBLE PRECISION NOT NULL,
                    created DOUBLE PRECISION NOT NULL,
                    finished DOUBLE PRECISION
                )
                """,

                """
                CREATE TABLE IF NOT EXISTS withdrawals (
                    id BIGSERIAL PRIMARY KEY,
                    user_id BIGINT NOT NULL,
                    amount BIGINT NOT NULL,
                    fee BIGINT NOT NULL DEFAULT 1000,
                    account_number TEXT NOT NULL,
                    account_name TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    status TEXT DEFAULT 'PENDING',
                    created DOUBLE PRECISION NOT NULL
                )
                """,

                """
                CREATE TABLE IF NOT EXISTS telegram_auth (
                    user_id BIGINT PRIMARY KEY,
                    phone TEXT,
                    phone_code_hash TEXT,
                    updated DOUBLE PRECISION NOT NULL
                )
                """,

                """
                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """,

                """
                INSERT INTO app_settings(key,value)
                VALUES ('broadcast_message','')
                ON CONFLICT(key) DO NOTHING
                """,

                """
                INSERT INTO app_settings(key,value)
                VALUES ('blast_rounds','1')
                ON CONFLICT(key) DO NOTHING
                """
            ]

            for statement in statements:
                c.execute(statement)

            c.execute("""
                ALTER TABLE withdrawals
                ADD COLUMN IF NOT EXISTS fee BIGINT NOT NULL DEFAULT 1000
            """)

            c.execute(
                """
                UPDATE campaigns
                SET status='STOPPED', finished=?
                WHERE status='RUNNING'
                """,
                (time.time(),)
            )

    else:

        with db() as c:

            c.executescript("""
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    email TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    referral_code TEXT UNIQUE NOT NULL,
                    referred_by INTEGER,
                    is_admin INTEGER DEFAULT 0,
                    created REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS wallets (
                    user_id INTEGER PRIMARY KEY,
                    balance INTEGER DEFAULT 0,
                    reserved INTEGER DEFAULT 0,
                    sent INTEGER DEFAULT 0,
                    failed INTEGER DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS referrals (
                    invitee_id INTEGER PRIMARY KEY,
                    referrer_id INTEGER NOT NULL,
                    created REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS campaigns (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    message TEXT NOT NULL,
                    status TEXT NOT NULL,
                    rounds INTEGER NOT NULL,
                    current_round INTEGER DEFAULT 0,
                    success INTEGER DEFAULT 0,
                    failed INTEGER DEFAULT 0,
                    delay REAL NOT NULL,
                    created REAL NOT NULL,
                    finished REAL
                );

                CREATE TABLE IF NOT EXISTS withdrawals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    amount INTEGER NOT NULL,
                    fee INTEGER NOT NULL DEFAULT 1000,
                    account_number TEXT NOT NULL,
                    account_name TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    status TEXT DEFAULT 'PENDING',
                    created REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS telegram_auth (
                    user_id INTEGER PRIMARY KEY,
                    phone TEXT,
                    phone_code_hash TEXT,
                    updated REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                INSERT OR IGNORE INTO app_settings(key,value)
                VALUES ('broadcast_message','');

                INSERT OR IGNORE INTO app_settings(key,value)
                VALUES ('blast_rounds','1');
            """)

            columns = {
                row[1]
                for row in c.execute(
                    "PRAGMA table_info(withdrawals)"
                ).fetchall()
            }

            if "fee" not in columns:
                c.execute("""
                    ALTER TABLE withdrawals
                    ADD COLUMN fee INTEGER NOT NULL DEFAULT 1000
                """)

            c.execute(
                """
                UPDATE campaigns
                SET status='STOPPED', finished=?
                WHERE status='RUNNING'
                """,
                (time.time(),)
            )


init_db()


# =========================================================
# GENERAL HELPERS
# =========================================================

def money(value):
    return "Rp " + f"{int(value):,}".replace(",", ".")


def current_user():

    uid = session.get("uid")

    if not uid:
        return None

    with db() as c:
        return c.execute(
            "SELECT * FROM users WHERE id=?",
            (uid,)
        ).fetchone()


def login_required(fn):

    @wraps(fn)
    def wrapped(*args, **kwargs):

        user = current_user()

        if user is None:
            session.clear()
            flash(
                "Sesi login sudah tidak valid. Silakan masuk kembali.",
                "warning"
            )
            return redirect(url_for("login"))

        return fn(*args, **kwargs)

    return wrapped


def admin_required(fn):

    @wraps(fn)
    def wrapped(*args, **kwargs):

        user = current_user()

        if not user or not user["is_admin"]:
            abort(403)

        return fn(*args, **kwargs)

    return wrapped


def wallet_for(uid):

    with db() as c:

        c.execute(
            """
            INSERT INTO wallets(user_id)
            VALUES (?)
            ON CONFLICT(user_id) DO NOTHING
            """,
            (uid,)
        )

        return c.execute(
            "SELECT * FROM wallets WHERE user_id=?",
            (uid,)
        ).fetchone()


@app.context_processor
def inject_globals():

    return {
        "me": current_user(),
        "money": money
    }


# =========================================================
# LANDING PAGE
# =========================================================

@app.route("/")
def index():

    if session.get("uid"):
        return redirect(url_for("dashboard"))

    return render_template("landing.html")


# =========================================================
# REGISTER
# =========================================================

@app.route("/register", methods=["GET", "POST"])
def register():

    if request.method == "POST":

        email = request.form.get(
            "email", ""
        ).strip().lower()

        password = request.form.get("password", "")
        confirm = request.form.get("confirm", "")

        referral_code = request.form.get(
            "ref", ""
        ).strip()

        if not re.fullmatch(
            r"[^@\s]+@[^@\s]+\.[^@\s]+",
            email
        ):

            flash("Format email tidak valid.", "danger")

        elif len(password) < 10:

            flash("Password minimal 10 karakter.", "danger")

        elif password != confirm:

            flash("Konfirmasi password tidak sama.", "danger")

        else:

            with db() as c:

                exists = c.execute(
                    "SELECT id FROM users WHERE email=?",
                    (email,)
                ).fetchone()

                if exists:

                    flash("Email sudah terdaftar.", "danger")

                else:

                    code = secrets.token_urlsafe(12)

                    referrer = None

                    if referral_code:

                        referrer = c.execute(
                            """
                            SELECT id FROM users
                            WHERE referral_code=?
                            """,
                            (referral_code,)
                        ).fetchone()

                    is_admin = int(
                        bool(
                            ADMIN_EMAIL and
                            email == ADMIN_EMAIL
                        )
                    )

                    cur = c.execute(
                        """
                        INSERT INTO users(
                            email,
                            password_hash,
                            referral_code,
                            referred_by,
                            is_admin,
                            created
                        )
                        VALUES(?,?,?,?,?,?)
                        RETURNING id
                        """,
                        (
                            email,
                            generate_password_hash(password),
                            code,
                            referrer["id"] if referrer else None,
                            is_admin,
                            time.time()
                        )
                    )

                    uid = cur.fetchone()["id"]

                    c.execute(
                        "INSERT INTO wallets(user_id) VALUES (?)",
                        (uid,)
                    )

                    if referrer and referrer["id"] != uid:

                        c.execute(
                            """
                            INSERT INTO referrals(
                                invitee_id,
                                referrer_id,
                                created
                            )
                            VALUES(?,?,?)
                            """,
                            (
                                uid,
                                referrer["id"],
                                time.time()
                            )
                        )

                        c.execute(
                            """
                            UPDATE wallets
                            SET balance=balance+?
                            WHERE user_id=?
                            """,
                            (
                                REFERRAL_REWARD,
                                referrer["id"]
                            )
                        )

                    session.clear()
                    session["uid"] = uid
                    session.permanent = True

                    flash(
                        "Akun BlastKita berhasil dibuat.",
                        "success"
                    )

                    return redirect(url_for("dashboard"))

    return render_template("auth.html", mode="register")


# =========================================================
# LOGIN
# =========================================================

@app.route("/login", methods=["GET", "POST"])
def login():

    if request.method == "POST":

        email = request.form.get(
            "email", ""
        ).strip().lower()

        password = request.form.get("password", "")

        with db() as c:

            user = c.execute(
                "SELECT * FROM users WHERE email=?",
                (email,)
            ).fetchone()

        if user and check_password_hash(
            user["password_hash"],
            password
        ):

            session.clear()
            session["uid"] = user["id"]
            session.permanent = True

            return redirect(url_for("dashboard"))

        flash("Email atau password salah.", "danger")

    return render_template("auth.html", mode="login")


# =========================================================
# LOGOUT
# =========================================================

@app.route("/logout")
def logout():

    session.clear()

    flash("Kamu sudah logout.", "success")

    return redirect(url_for("index"))


# =========================================================
# DASHBOARD
# =========================================================

@app.route("/dashboard")
@login_required
def dashboard():

    user = current_user()
    wallet = wallet_for(user["id"])

    with db() as c:

        referral_count = c.execute(
            """
            SELECT COUNT(*) n
            FROM referrals
            WHERE referrer_id=?
            """,
            (user["id"],)
        ).fetchone()["n"]

        campaigns = c.execute(
            """
            SELECT * FROM campaigns
            WHERE user_id=?
            ORDER BY id DESC
            LIMIT 5
            """,
            (user["id"],)
        ).fetchall()

        jakarta_now = datetime.now(
            timezone(timedelta(hours=7))
        )

        midnight = jakarta_now.replace(
            hour=0,
            minute=0,
            second=0,
            microsecond=0
        ).timestamp()

        today_success = c.execute(
            """
            SELECT COALESCE(SUM(success),0) n
            FROM campaigns
            WHERE user_id=? AND created>=?
            """,
            (user["id"], midnight)
        ).fetchone()["n"]

    session_file = SESSIONS_DIR / f"{user['id']}.session"

    telegram_connected = (
        session_file.exists() and
        session_file.stat().st_size > 0
    )

    return render_template(
        "dashboard.html",
        wallet=wallet,
        referral_count=referral_count,
        campaigns=campaigns,
        telegram_connected=telegram_connected,
        today_income=today_success * REWARD
    )


# =========================================================
# TELEGRAM CONNECT
# =========================================================

@app.route("/telegram", methods=["GET", "POST"])
@login_required
def telegram_connect():

    uid = current_user()["id"]

    api_id = int(os.getenv("API_ID", "0"))
    api_hash = os.getenv("API_HASH", "").strip()

    if not api_id or not api_hash:

        flash(
            "Admin belum mengatur API_ID dan API_HASH.",
            "danger"
        )

        return redirect(url_for("dashboard"))

    if request.method == "POST":

        phone = request.form.get(
            "phone", ""
        ).strip()

        if not re.fullmatch(
            r"\+?[0-9\s\-()]{7,25}",
            phone
        ):

            flash(
                "Nomor telepon tidak valid. "
                "Gunakan kode negara, misalnya +62.",
                "danger"
            )

            return redirect(url_for("telegram_connect"))

        phone = re.sub(r"[\s\-()]", "", phone)

        try:

            from telethon import TelegramClient

            client = TelegramClient(
                str(SESSIONS_DIR / str(uid)),
                api_id,
                api_hash
            )

            async def send_code():

                await client.connect()

                try:

                    if await client.is_user_authorized():
                        return "already"

                    sent = await client.send_code_request(phone)

                    return sent.phone_code_hash

                finally:
                    await client.disconnect()

            code_hash = asyncio.run(send_code())

            if code_hash == "already":

                flash(
                    "Akun Telegram sudah terhubung.",
                    "success"
                )

                return redirect(url_for("dashboard"))

            with db() as c:

                c.execute(
                    """
                    INSERT INTO telegram_auth(
                        user_id,
                        phone,
                        phone_code_hash,
                        updated
                    )
                    VALUES(?,?,?,?)
                    ON CONFLICT(user_id) DO UPDATE SET
                        phone=excluded.phone,
                        phone_code_hash=excluded.phone_code_hash,
                        updated=excluded.updated
                    """,
                    (
                        uid,
                        phone,
                        code_hash,
                        time.time()
                    )
                )

            flash(
                "Kode Telegram diminta. "
                "Masukkan kode di halaman verifikasi.",
                "success"
            )

            return redirect(url_for("telegram_verify"))

        except Exception:

            app.logger.exception(
                "Telegram send code failed"
            )

            flash(
                "Tidak dapat meminta kode Telegram. "
                "Periksa API Telegram dan coba lagi.",
                "danger"
            )

    session_file = SESSIONS_DIR / f"{uid}.session"

    telegram_connected = (
        session_file.exists() and
        session_file.stat().st_size > 0
    )

    return render_template(
        "telegram.html",
        telegram_connected=telegram_connected
    )


# =========================================================
# TELEGRAM VERIFY
# =========================================================

@app.route("/telegram/verify", methods=["GET", "POST"])
@login_required
def telegram_verify():

    uid = current_user()["id"]

    with db() as c:

        auth = c.execute(
            "SELECT * FROM telegram_auth WHERE user_id=?",
            (uid,)
        ).fetchone()

    if not auth:

        flash(
            "Mulai proses hubungkan Telegram terlebih dahulu.",
            "warning"
        )

        return redirect(url_for("telegram_connect"))

    if request.method == "POST":

        code = request.form.get(
            "code", ""
        ).strip().replace(" ", "")

        password = request.form.get("password", "")

        if not code and not password:

            flash(
                "Masukkan kode Telegram atau password 2FA.",
                "danger"
            )

            return redirect(url_for("telegram_verify"))

        try:

            from telethon import TelegramClient
            from telethon.errors import SessionPasswordNeededError

            api_id = int(os.getenv("API_ID", "0"))
            api_hash = os.getenv("API_HASH", "").strip()

            client = TelegramClient(
                str(SESSIONS_DIR / str(uid)),
                api_id,
                api_hash
            )

            async def sign_in():

                await client.connect()

                try:

                    if password:

                        await client.sign_in(
                            password=password
                        )

                    else:

                        await client.sign_in(
                            phone=auth["phone"],
                            code=code,
                            phone_code_hash=auth["phone_code_hash"]
                        )

                    return await client.get_me()

                finally:
                    await client.disconnect()

            asyncio.run(sign_in())

            with db() as c:

                c.execute(
                    "DELETE FROM telegram_auth WHERE user_id=?",
                    (uid,)
                )

            flash(
                "Akun Telegram berhasil dihubungkan.",
                "success"
            )

            return redirect(url_for("dashboard"))

        except SessionPasswordNeededError:

            flash(
                "Akun ini memakai verifikasi 2 langkah. "
                "Masukkan password 2FA.",
                "warning"
            )

        except Exception:

            app.logger.exception(
                "Telegram sign in failed"
            )

            flash(
                "Verifikasi gagal. Periksa kode atau password.",
                "danger"
            )

    return render_template(
        "telegram_verify.html",
        phone=auth["phone"]
    )


# =========================================================
# BROADCAST
# =========================================================

@app.route("/broadcast", methods=["GET", "POST"])
@login_required
def broadcast():

    uid = current_user()["id"]

    session_file = SESSIONS_DIR / f"{uid}.session"

    with db() as c:

        setting = c.execute(
            """
            SELECT value FROM app_settings
            WHERE key='broadcast_message'
            """
        ).fetchone()

    official_message = (
        setting["value"].strip()
        if setting else ""
    )

    if request.method == "POST":

        message = official_message

        try:

            mode = request.form.get(
                "mode", "cepat"
            ).strip().lower()

            delay = float(
                DELAY_MODES.get(mode, DEFAULT_DELAY)
            )

            with db() as c:

                rounds_row = c.execute(
                    """
                    SELECT value FROM app_settings
                    WHERE key='blast_rounds'
                    """
                ).fetchone()

            rounds = int(
                rounds_row["value"]
                if rounds_row else 1
            )

        except (ValueError, TypeError):

            flash(
                "Pengaturan putaran admin atau mode jeda tidak valid.",
                "danger"
            )

            return redirect(url_for("telegram_connect"))

        if not session_file.exists():

            flash(
                "Hubungkan akun Telegram terlebih dahulu.",
                "warning"
            )

        elif not message:

            flash(
                "Admin belum mengatur teks broadcast.",
                "danger"
            )

        elif len(message) > 4000:

            flash(
                "Teks broadcast melebihi 4.000 karakter.",
                "danger"
            )

        elif not 1 <= rounds <= MAX_ROUNDS:

            flash(
                f"Putaran admin harus antara 1 sampai {MAX_ROUNDS:,}.",
                "danger"
            )

        elif delay < MIN_DELAY:

            flash(
                f"Jeda minimum adalah {MIN_DELAY} detik.",
                "danger"
            )

        else:

            with ACTIVE_LOCK:

                if uid in ACTIVE:

                    flash(
                        "Kampanye kamu sedang berjalan.",
                        "warning"
                    )

                else:

                    with db() as c:

                        cur = c.execute(
                            """
                            INSERT INTO campaigns(
                                user_id,
                                message,
                                status,
                                rounds,
                                delay,
                                created
                            )
                            VALUES(?,?,'QUEUED',?,?,?)
                            RETURNING id
                            """,
                            (
                                uid,
                                message,
                                rounds,
                                delay,
                                time.time()
                            )
                        )

                        campaign_id = cur.fetchone()["id"]

                    thread = threading.Thread(
                        target=campaign_worker,
                        args=(
                            uid,
                            campaign_id,
                            message,
                            rounds,
                            delay
                        ),
                        daemon=True
                    )

                    ACTIVE[uid] = thread
                    thread.start()

                    flash(
                        "Blast dimasukkan ke antrean.",
                        "success"
                    )

    return redirect(url_for("telegram_connect"))


# =========================================================
# CAMPAIGN WORKER
# =========================================================

def campaign_worker(
    uid,
    campaign_id,
    message,
    rounds,
    delay
):

    try:

        asyncio.run(
            run_telegram_campaign(
                uid,
                campaign_id,
                message,
                rounds,
                delay
            )
        )

    except Exception:

        app.logger.exception(
            "Campaign failed: %s",
            campaign_id
        )

        with db() as c:

            c.execute(
                """
                UPDATE campaigns
                SET status='ERROR', finished=?
                WHERE id=?
                """,
                (time.time(), campaign_id)
            )

    finally:

        with ACTIVE_LOCK:
            ACTIVE.pop(uid, None)


async def run_telegram_campaign(
    uid,
    campaign_id,
    message,
    rounds,
    delay
):

    from telethon import TelegramClient

    from telethon.errors import (
        FloodWaitError,
        ChatWriteForbiddenError,
        UserBannedInChannelError
    )

    from telethon.tl.types import Chat

    api_id = int(os.getenv("API_ID", "0"))
    api_hash = os.getenv("API_HASH", "").strip()

    client = TelegramClient(
        str(SESSIONS_DIR / str(uid)),
        api_id,
        api_hash
    )

    status = "FINISHED"

    await client.connect()

    try:

        if not await client.is_user_authorized():

            raise RuntimeError(
                "Telegram session tidak authorized."
            )

        me = await client.get_me()

        with db() as c:

            c.execute(
                """
                UPDATE campaigns
                SET status='RUNNING'
                WHERE id=?
                """,
                (campaign_id,)
            )

        for round_no in range(1, rounds + 1):

            with db() as c:

                c.execute(
                    """
                    UPDATE campaigns
                    SET current_round=?
                    WHERE id=?
                    """,
                    (round_no, campaign_id)
                )

            async for dialog in client.iter_dialogs():

                entity = dialog.entity

                is_group = (
                    isinstance(entity, Chat) or
                    bool(getattr(entity, "megagroup", False))
                )

                if not is_group:
                    continue

                try:

                    perms = await client.get_permissions(
                        entity,
                        me
                    )

                    is_admin = bool(
                        getattr(perms, "is_admin", False) or
                        getattr(perms, "is_creator", False)
                    )

                    can_send = (
                        getattr(perms, "send_messages", True)
                        is not False
                    )

                    if not is_admin or not can_send:

                        with db() as c:

                            c.execute(
                                """
                                UPDATE campaigns
                                SET failed=failed+1
                                WHERE id=?
                                """,
                                (campaign_id,)
                            )

                            c.execute(
                                """
                                UPDATE wallets
                                SET failed=failed+1
                                WHERE user_id=?
                                """,
                                (uid,)
                            )

                        continue

                    await client.send_message(
                        entity,
                        message
                    )

                    with db() as c:

                        c.execute(
                            """
                            UPDATE campaigns
                            SET success=success+1
                            WHERE id=?
                            """,
                            (campaign_id,)
                        )

                        c.execute(
                            """
                            UPDATE wallets
                            SET sent=sent+1,
                                balance=balance+?
                            WHERE user_id=?
                            """,
                            (REWARD, uid)
                        )

                    await asyncio.sleep(delay)

                except FloodWaitError:

                    status = "FLOOD_WAIT"

                    with db() as c:

                        c.execute(
                            """
                            UPDATE campaigns
                            SET failed=failed+1
                            WHERE id=?
                            """,
                            (campaign_id,)
                        )

                        c.execute(
                            """
                            UPDATE wallets
                            SET failed=failed+1
                            WHERE user_id=?
                            """,
                            (uid,)
                        )

                    break

                except (
                    ChatWriteForbiddenError,
                    UserBannedInChannelError
                ):

                    with db() as c:

                        c.execute(
                            """
                            UPDATE campaigns
                            SET failed=failed+1
                            WHERE id=?
                            """,
                            (campaign_id,)
                        )

                        c.execute(
                            """
                            UPDATE wallets
                            SET failed=failed+1
                            WHERE user_id=?
                            """,
                            (uid,)
                        )

                except Exception:

                    app.logger.exception(
                        "Failed sending campaign %s",
                        campaign_id
                    )

                    with db() as c:

                        c.execute(
                            """
                            UPDATE campaigns
                            SET failed=failed+1
                            WHERE id=?
                            """,
                            (campaign_id,)
                        )

                        c.execute(
                            """
                            UPDATE wallets
                            SET failed=failed+1
                            WHERE user_id=?
                            """,
                            (uid,)
                        )

            if status == "FLOOD_WAIT":
                break

        with db() as c:

            c.execute(
                """
                UPDATE campaigns
                SET status=?, finished=?
                WHERE id=?
                """,
                (
                    status,
                    time.time(),
                    campaign_id
                )
            )

    finally:

        await client.disconnect()


# =========================================================
# HISTORY
# =========================================================

@app.route("/history")
@login_required
def history():

    with db() as c:

        rows = c.execute(
            """
            SELECT * FROM campaigns
            WHERE user_id=?
            ORDER BY id DESC
            LIMIT 100
            """,
            (session["uid"],)
        ).fetchall()

    return render_template(
        "history.html",
        rows=rows
    )


# =========================================================
# REFERRAL
# =========================================================

@app.route("/referral")
@login_required
def referral():

    uid = session["uid"]
    user = current_user()

    with db() as c:

        count = c.execute(
            """
            SELECT COUNT(*) n
            FROM referrals
            WHERE referrer_id=?
            """,
            (uid,)
        ).fetchone()["n"]

        rows = c.execute(
            """
            SELECT u.email,r.created
            FROM referrals r
            JOIN users u ON u.id=r.invitee_id
            WHERE r.referrer_id=?
            ORDER BY r.created DESC
            """,
            (uid,)
        ).fetchall()

    link = (
        request.url_root.rstrip("/") +
        "/register?ref=" +
        user["referral_code"]
    )

    return render_template(
        "referral.html",
        count=count,
        link=link,
        rows=rows,
        commission=count * REFERRAL_REWARD,
        min_referrals=MIN_REFERRALS
    )


# =========================================================
# WITHDRAW
# =========================================================

@app.route("/withdraw", methods=["GET", "POST"])
@login_required
def withdraw():

    uid = session["uid"]

    wallet = wallet_for(uid)

    with db() as c:

        ref_count = c.execute(
            """
            SELECT COUNT(*) n
            FROM referrals
            WHERE referrer_id=?
            """,
            (uid,)
        ).fetchone()["n"]

    if request.method == "POST":

        try:

            amount = int(
                request.form.get("amount", "0")
            )

        except ValueError:

            amount = 0

        account = request.form.get(
            "account", ""
        ).strip()

        name = request.form.get(
            "account_name", ""
        ).strip()

        provider = request.form.get(
            "provider", ""
        ).strip()

        available = (
            wallet["balance"] -
            wallet["reserved"]
        )

        required = amount + WITHDRAW_FEE

        if amount not in WITHDRAW_OPTIONS:

            flash(
                "Pilih nominal withdraw yang tersedia.",
                "danger"
            )

        elif available < required:

            flash(
                f"Saldo kurang. Dibutuhkan {money(required)} "
                f"termasuk biaya admin {money(WITHDRAW_FEE)}.",
                "danger"
            )

        elif ref_count < MIN_REFERRALS:

            flash(
                f"Saldo mencukupi. Undang {MIN_REFERRALS} "
                f"teman valid terlebih dahulu. "
                f"Saat ini {ref_count}/{MIN_REFERRALS} teman.",
                "warning"
            )

        elif not account.isdigit() or not name or not provider:

            flash(
                "Lengkapi nomor rekening, nama, dan bank/e-wallet.",
                "danger"
            )

        else:

            with db() as c:

                c.execute("BEGIN IMMEDIATE")

                cur = c.execute(
                    """
                    UPDATE wallets
                    SET reserved=reserved+?
                    WHERE user_id=?
                    AND (balance-reserved)>=?
                    """,
                    (
                        required,
                        uid,
                        required
                    )
                )

                if cur.rowcount:

                    c.execute(
                        """
                        INSERT INTO withdrawals(
                            user_id,
                            amount,
                            fee,
                            account_number,
                            account_name,
                            provider,
                            created
                        )
                        VALUES(?,?,?,?,?,?,?)
                        """,
                        (
                            uid,
                            amount,
                            WITHDRAW_FEE,
                            account,
                            name[:100],
                            provider[:80],
                            time.time()
                        )
                    )

                    flash(
                        "Pengajuan withdraw berhasil dikirim "
                        "dan menunggu admin.",
                        "success"
                    )

                    return redirect(url_for("withdraw"))

                flash(
                    "Saldo berubah atau tidak mencukupi. Coba lagi.",
                    "danger"
                )

    with db() as c:

        rows = c.execute(
            """
            SELECT * FROM withdrawals
            WHERE user_id=?
            ORDER BY id DESC
            LIMIT 30
            """,
            (uid,)
        ).fetchall()

    wallet = wallet_for(uid)

    return render_template(
        "withdraw.html",
        wallet=wallet,
        rows=rows,
        ref_count=ref_count,
        min_referrals=MIN_REFERRALS,
        min_withdraw=MIN_WITHDRAW,
        options=WITHDRAW_OPTIONS,
        withdraw_fee=WITHDRAW_FEE
    )


# =========================================================
# ADMIN DASHBOARD
# =========================================================

@app.route("/admin")
@login_required
@admin_required
def admin():

    with db() as c:

        users = c.execute(
            """
            SELECT
                u.id,
                u.email,
                u.created,
                w.balance,
                w.sent,
                w.failed
            FROM users u
            LEFT JOIN wallets w ON w.user_id=u.id
            ORDER BY u.id DESC
            LIMIT 100
            """
        ).fetchall()

        withdrawals = c.execute(
            """
            SELECT x.*,u.email
            FROM withdrawals x
            JOIN users u ON u.id=x.user_id
            ORDER BY x.id DESC
            LIMIT 100
            """
        ).fetchall()

        stats = {
            "users": c.execute(
                "SELECT COUNT(*) n FROM users"
            ).fetchone()["n"],

            "campaigns": c.execute(
                "SELECT COUNT(*) n FROM campaigns"
            ).fetchone()["n"],

            "pending": c.execute(
                """
                SELECT COUNT(*) n
                FROM withdrawals
                WHERE status='PENDING'
                """
            ).fetchone()["n"]
        }

        setting = c.execute(
            """
            SELECT value FROM app_settings
            WHERE key='broadcast_message'
            """
        ).fetchone()

        rounds_setting = c.execute(
            """
            SELECT value FROM app_settings
            WHERE key='blast_rounds'
            """
        ).fetchone()

    return render_template(
        "admin.html",
        users=users,
        withdrawals=withdrawals,
        stats=stats,
        broadcast_message=(
            setting["value"] if setting else ""
        ),
        blast_rounds=int(
            rounds_setting["value"]
            if rounds_setting else 1
        ),
        max_rounds=MAX_ROUNDS
    )


# =========================================================
# ADMIN BROADCAST TEXT
# =========================================================

@app.post("/admin/broadcast-text")
@login_required
@admin_required
def admin_broadcast_text():

    message = request.form.get(
        "message", ""
    ).strip()

    if not message:

        flash(
            "Teks broadcast tidak boleh kosong.",
            "danger"
        )

    elif len(message) > 4000:

        flash(
            "Teks broadcast maksimal 4.000 karakter.",
            "danger"
        )

    else:

        with db() as c:

            c.execute(
                """
                INSERT INTO app_settings(key,value)
                VALUES('broadcast_message',?)
                ON CONFLICT(key) DO UPDATE
                SET value=excluded.value
                """,
                (message,)
            )

        flash(
            "Teks broadcast resmi berhasil diperbarui.",
            "success"
        )

    return redirect(url_for("admin"))


# =========================================================
# ADMIN BLAST SETTINGS
# =========================================================

@app.post("/admin/blast-settings")
@login_required
@admin_required
def admin_blast_settings():

    try:

        rounds = int(
            request.form.get("rounds", "1")
        )

    except ValueError:

        rounds = 0

    if not 1 <= rounds <= MAX_ROUNDS:

        flash(
            f"Jumlah putaran harus 1 sampai {MAX_ROUNDS:,}.",
            "danger"
        )

    else:

        with db() as c:

            c.execute(
                """
                INSERT INTO app_settings(key,value)
                VALUES('blast_rounds',?)
                ON CONFLICT(key) DO UPDATE
                SET value=excluded.value
                """,
                (str(rounds),)
            )

        flash(
            "Pengaturan putaran Blast berhasil disimpan.",
            "success"
        )

    return redirect(url_for("admin"))


# =========================================================
# PROFILE
# =========================================================

@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():

    user = current_user()

    if request.method == "POST":

        old = request.form.get(
            "current_password", ""
        )

        new = request.form.get(
            "new_password", ""
        )

        confirm = request.form.get(
            "confirm_password", ""
        )

        if not check_password_hash(
            user["password_hash"],
            old
        ):

            flash(
                "Password saat ini salah.",
                "danger"
            )

        elif len(new) < 10:

            flash(
                "Password baru minimal 10 karakter.",
                "danger"
            )

        elif new != confirm:

            flash(
                "Konfirmasi password baru tidak cocok.",
                "danger"
            )

        else:

            with db() as c:

                c.execute(
                    """
                    UPDATE users
                    SET password_hash=?
                    WHERE id=?
                    """,
                    (
                        generate_password_hash(new),
                        user["id"]
                    )
                )

            flash(
                "Password berhasil diubah.",
                "success"
            )

            return redirect(url_for("profile"))

    return render_template("profile.html")


# =========================================================
# ADMIN WITHDRAW APPROVE / REJECT
# =========================================================

@app.post("/admin/withdraw/<int:withdrawal_id>/<action>")
@login_required
@admin_required
def admin_withdraw(withdrawal_id, action):

    if action not in ("approve", "reject"):
        abort(404)

    with db() as c:

        c.execute("BEGIN IMMEDIATE")

        row = c.execute(
            """
            SELECT *
            FROM withdrawals
            WHERE id=? AND status='PENDING'
            """,
            (withdrawal_id,)
        ).fetchone()

        if not row:

            flash(
                "Transaksi tidak ditemukan atau sudah diproses.",
                "warning"
            )

        elif action == "approve":

            c.execute(
                """
                UPDATE withdrawals
                SET status='APPROVED'
                WHERE id=?
                """,
                (withdrawal_id,)
            )

            c.execute(
                """
                UPDATE wallets
                SET reserved=MAX(0,reserved-?),
                    balance=MAX(0,balance-?)
                WHERE user_id=?
                """,
                (
                    row["amount"] + row["fee"],
                    row["amount"] + row["fee"],
                    row["user_id"]
                )
            )

            flash(
                "Withdraw disetujui.",
                "success"
            )

        else:

            c.execute(
                """
                UPDATE withdrawals
                SET status='REJECTED'
                WHERE id=?
                """,
                (withdrawal_id,)
            )

            c.execute(
                """
                UPDATE wallets
                SET reserved=MAX(0,reserved-?)
                WHERE user_id=?
                """,
                (
                    row["amount"] + row["fee"],
                    row["user_id"]
                )
            )

            flash(
                "Withdraw ditolak dan saldo dikembalikan "
                "ke saldo tersedia.",
                "success"
            )

    return redirect(url_for("admin"))


# =========================================================
# ERROR HANDLERS
# =========================================================

@app.errorhandler(403)
def forbidden(_):

    return render_template(
        "error.html",
        code=403,
        message="Akses ditolak."
    ), 403


@app.errorhandler(404)
def not_found(_):

    return render_template(
        "error.html",
        code=404,
        message="Halaman tidak ditemukan."
    ), 404


# =========================================================
# START APPLICATION
# =========================================================

if __name__ == "__main__":

    app.run(
        host="0.0.0.0",
        port=int(os.getenv("PORT", "5000")),
        debug=False
    )
