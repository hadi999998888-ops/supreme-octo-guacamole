import os
import re
import time
import uuid
import hmac
import sqlite3
import secrets
from pathlib import Path
from contextlib import contextmanager
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, UploadFile, File, Form, Header, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / "Token.env")

DB_PATH = ROOT / "hazard.db"
UPLOAD_DIR = ROOT / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)

ADMIN_SECRET = os.getenv("ADMIN_SECRET", "")
MAX_UPLOAD = 50 * 1024 * 1024
ALLOWED_EXTENSIONS = {
    ".html", ".htm", ".zip", ".pdf", ".png", ".jpg", ".jpeg",
    ".webp", ".mp4", ".txt", ".js", ".css"
}

app = FastAPI(title="Hazard Studio API", version="2.0.0")


@contextmanager
def db():
    con = sqlite3.connect(DB_PATH, timeout=20)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA busy_timeout=20000")
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def init_db():
    with db() as con:
        con.execute("PRAGMA journal_mode=WAL")
        con.executescript("""
        CREATE TABLE IF NOT EXISTS keys (
            code TEXT PRIMARY KEY,
            days INTEGER NOT NULL,
            created_at REAL NOT NULL,
            expires_at REAL,
            key_type TEXT NOT NULL DEFAULT 'paid',
            max_uses INTEGER NOT NULL DEFAULT 1,
            uses INTEGER NOT NULL DEFAULT 0,
            request_id TEXT UNIQUE,
            note TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS activations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            key_code TEXT NOT NULL REFERENCES keys(code) ON DELETE CASCADE,
            device_id TEXT NOT NULL,
            activated_at REAL NOT NULL,
            UNIQUE(key_code, device_id)
        );
        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            file TEXT NOT NULL,
            created_at REAL NOT NULL
        );
        """)
        # Migrate databases created by the previous version.
        cols = {r["name"] for r in con.execute("PRAGMA table_info(keys)")}
        legacy_keys = "expires" in cols and "created_at" not in cols
        additions = {
            "created_at": "REAL NOT NULL DEFAULT 0",
            "expires_at": "REAL",
            "key_type": "TEXT NOT NULL DEFAULT 'paid'",
            "max_uses": "INTEGER NOT NULL DEFAULT 1",
            "uses": "INTEGER NOT NULL DEFAULT 0",
            "request_id": "TEXT",
            "note": "TEXT DEFAULT ''",
        }
        for name, declaration in additions.items():
            if name not in cols:
                con.execute(f"ALTER TABLE keys ADD COLUMN {name} {declaration}")
        pcols = {r["name"] for r in con.execute("PRAGMA table_info(products)")}
        if "created_at" not in pcols:
            con.execute("ALTER TABLE products ADD COLUMN created_at REAL NOT NULL DEFAULT 0")
        # Preserve old keys: their former `uses` column represented the
        # activation limit, so migrate them as giveaway licenses.
        old_cols = {r["name"] for r in con.execute("PRAGMA table_info(keys)")}
        if "expires" in old_cols:
            con.execute("UPDATE keys SET expires_at=expires WHERE expires_at IS NULL AND expires>0")
        if legacy_keys:
            con.execute("UPDATE keys SET max_uses=CASE WHEN uses>0 THEN uses ELSE 1 END, uses=0, key_type='giveaway'")
        activation_cols = {r["name"] for r in con.execute("PRAGMA table_info(activations)")}
        if activation_cols and not {"key_code", "device_id", "activated_at"}.issubset(activation_cols):
            con.execute("ALTER TABLE activations RENAME TO activations_legacy")
            con.execute("""CREATE TABLE activations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                key_code TEXT NOT NULL REFERENCES keys(code) ON DELETE CASCADE,
                device_id TEXT NOT NULL,
                activated_at REAL NOT NULL,
                UNIQUE(key_code, device_id)
            )""")
        con.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_keys_request_id ON keys(request_id)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_activations_key ON activations(key_code)")


init_db()


def require_admin(token: str):
    if not ADMIN_SECRET or ADMIN_SECRET == "CHANGE_ME":
        raise HTTPException(503, "Сначала задайте ADMIN_SECRET в Token.env")
    if not token or not hmac.compare_digest(token, ADMIN_SECRET):
        raise HTTPException(403, "Доступ запрещён")


def make_code():
    return "HZ-" + secrets.token_hex(8).upper()


def key_expiry(days: int):
    return None if days == 0 else time.time() + days * 86400


def check_license(con, code: str, device_id: str):
    row = con.execute("SELECT * FROM keys WHERE code=?", (code,)).fetchone()
    if not row:
        raise HTTPException(400, "Ключ не найден")
    if row["expires_at"] is not None and row["expires_at"] <= time.time():
        raise HTTPException(400, "Срок действия ключа истёк")

    existing = con.execute(
        "SELECT id FROM activations WHERE key_code=? AND device_id=?",
        (code, device_id)
    ).fetchone()
    if existing:
        return row

    if row["key_type"] == "paid":
        # A paid key belongs to the first device that activates it.
        if row["uses"] >= 1:
            raise HTTPException(409, "Этот ключ уже привязан к другому устройству")
        con.execute(
            "INSERT INTO activations(key_code, device_id, activated_at) VALUES(?,?,?)",
            (code, device_id, time.time())
        )
        con.execute("UPDATE keys SET uses=1 WHERE code=?", (code,))
    else:
        # Giveaway keys may be activated by several different devices,
        # up to the number of activations configured by the owner.
        if row["uses"] >= row["max_uses"]:
            raise HTTPException(409, "Лимит активаций этого розыгрышного ключа исчерпан")
        con.execute(
            "INSERT INTO activations(key_code, device_id, activated_at) VALUES(?,?,?)",
            (code, device_id, time.time())
        )
        con.execute("UPDATE keys SET uses=uses+1 WHERE code=?", (code,))
    return row


class ActivateRequest(BaseModel):
    key: str = Field(min_length=5, max_length=80)
    device_id: str = Field(min_length=8, max_length=128)


class CreateKeyRequest(BaseModel):
    days: int = Field(ge=0, le=36500)
    key_type: str = Field(default="giveaway", pattern="^(paid|giveaway)$")
    uses: int = Field(default=1, ge=1, le=10000)
    request_id: Optional[str] = Field(default=None, max_length=120)
    note: str = Field(default="", max_length=200)


@app.get("/")
def home():
    return FileResponse(ROOT / "index.html")


@app.get("/health")
def health():
    return {"ok": True, "service": "Hazard Studio"}


@app.post("/api/activate")
def activate(payload: ActivateRequest):
    code = payload.key.strip().upper()
    device_id = payload.device_id.strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,128}", device_id):
        raise HTTPException(400, "Некорректный идентификатор устройства")
    with db() as con:
        # A catalog with no products still permits key activation.
        check_license(con, code, device_id)
        products = [dict(x) for x in con.execute(
            "SELECT id,name,file FROM products ORDER BY id DESC"
        )]
    return {"ok": True, "message": "Доступ успешно активирован. Устройство привязано.", "products": products}


@app.get("/api/products")
def products(
    license_key: str = Header(default="", alias="X-License-Key"),
    device_id: str = Header(default="", alias="X-Device-ID")
):
    if not license_key or not device_id:
        raise HTTPException(401, "Сначала активируйте ключ")
    with db() as con:
        check_license(con, license_key.strip().upper(), device_id)
        items = [dict(x) for x in con.execute(
            "SELECT id,name,file FROM products ORDER BY id DESC"
        )]
    return items


@app.get("/files/{filename}")
def get_file(
    filename: str,
    license_key: str = Query(default=""),
    device_id: str = Query(default="")
):
    safe_name = Path(filename).name
    if safe_name != filename:
        raise HTTPException(400, "Некорректное имя файла")
    with db() as con:
        check_license(con, license_key.strip().upper(), device_id)
        exists = con.execute("SELECT 1 FROM products WHERE file=?", (safe_name,)).fetchone()
    if not exists:
        raise HTTPException(404, "Файл не найден")
    path = UPLOAD_DIR / safe_name
    if not path.is_file():
        raise HTTPException(404, "Файл отсутствует на сервере")
    return FileResponse(path, filename=safe_name)


@app.get("/api/admin/check")
def admin_check(x_admin_token: str = Header(default="", alias="X-Admin-Token")):
    require_admin(x_admin_token)
    return {"ok": True}


@app.post("/api/admin/products")
async def add_product(
    name: str = Form(...),
    file: UploadFile = File(...),
    x_admin_token: str = Header(default="", alias="X-Admin-Token")
):
    require_admin(x_admin_token)
    clean_name = name.strip()
    if not clean_name or len(clean_name) > 100:
        raise HTTPException(400, "Название должно содержать от 1 до 100 символов")
    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(400, "Этот формат файла не поддерживается")
    data = await file.read(MAX_UPLOAD + 1)
    if not data:
        raise HTTPException(400, "Выберите файл")
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "Максимальный размер файла — 50 МБ")
    filename = uuid.uuid4().hex + ext
    path = UPLOAD_DIR / filename
    path.write_bytes(data)
    try:
        with db() as con:
            con.execute(
                "INSERT INTO products(name,file,created_at) VALUES(?,?,?)",
                (clean_name, filename, time.time())
            )
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return {"ok": True, "message": "Товар успешно опубликован"}


@app.post("/api/admin/keys")
def create_key(
    payload: CreateKeyRequest,
    x_admin_token: str = Header(default="", alias="X-Admin-Token")
):
    require_admin(x_admin_token)
    if payload.key_type == "paid" and payload.uses != 1:
        raise HTTPException(400, "Покупной ключ всегда рассчитан на одно устройство")
    with db() as con:
        if payload.request_id:
            old = con.execute(
                "SELECT code FROM keys WHERE request_id=?", (payload.request_id,)
            ).fetchone()
            if old:
                return {"ok": True, "key": old["code"], "reused": True}
        code = make_code()
        con.execute(
            """INSERT INTO keys(code,days,created_at,expires_at,key_type,max_uses,uses,request_id,note)
               VALUES(?,?,?,?,?,?,0,?,?)""",
            (code, payload.days, time.time(), key_expiry(payload.days),
             payload.key_type, payload.uses, payload.request_id, payload.note)
        )
    return {"ok": True, "key": code, "type": payload.key_type, "activations": payload.uses}


@app.get("/api/admin/keys")
def list_keys(x_admin_token: str = Header(default="", alias="X-Admin-Token")):
    require_admin(x_admin_token)
    with db() as con:
        rows = con.execute(
            """SELECT code,days,key_type,max_uses,uses,created_at,expires_at,note
               FROM keys ORDER BY created_at DESC LIMIT 200"""
        ).fetchall()
    return [dict(r) for r in rows]
