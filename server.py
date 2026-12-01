import os
import re
import uuid
import sqlite3
import secrets
from pathlib import Path
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI, Header, HTTPException, UploadFile, File, Form
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "hazardstudio.sqlite3"
UPLOAD_DIR = ROOT / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
ADMIN_SECRET = os.getenv("ADMIN_SECRET", "")

app = FastAPI(title="Hazard Studio API")


def db():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS licenses (
                code TEXT PRIMARY KEY,
                key_type TEXT NOT NULL,
                days INTEGER NOT NULL,
                max_uses INTEGER NOT NULL,
                uses INTEGER NOT NULL DEFAULT 0,
                expires_at TEXT,
                device_id TEXT,
                note TEXT DEFAULT '',
                request_id TEXT UNIQUE,
                created_at TEXT NOT NULL
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                file TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)


init_db()


def require_admin(token: str | None):
    if not ADMIN_SECRET or not secrets.compare_digest(token or "", ADMIN_SECRET):
        raise HTTPException(status_code=401, detail="Неверный секрет администратора")


def license_from_headers(key: str | None, device: str | None):
    if not key or not device:
        raise HTTPException(status_code=401, detail="Нужен ключ и ID устройства")
    with db() as con:
        row = con.execute("SELECT * FROM licenses WHERE code=?", (key.upper(),)).fetchone()
    if not row:
        raise HTTPException(status_code=403, detail="Ключ не найден")
    if row["expires_at"]:
        expiry = datetime.fromisoformat(row["expires_at"])
        if datetime.now(timezone.utc) >= expiry:
            raise HTTPException(status_code=403, detail="Срок действия ключа истёк")
    if row["key_type"] == "paid":
        if row["device_id"] and row["device_id"] != device:
            raise HTTPException(status_code=403, detail="Ключ уже привязан к другому устройству")
        if not row["device_id"]:
            with db() as con:
                con.execute("UPDATE licenses SET device_id=? WHERE code=?", (device, key.upper()))
    else:
        # Giveaway keys have a limited number of unique device activations.
        if row["device_id"] and row["device_id"] != device:
            raise HTTPException(status_code=403, detail="Этот ключ уже активирован")
    return row


class KeyRequest(BaseModel):
    days: int = Field(ge=0, le=36500)
    key_type: str = Field(pattern="^(paid|giveaway)$")
    uses: int = Field(default=1, ge=1, le=10000)
    request_id: str | None = None
    note: str = ""


@app.get("/", response_class=HTMLResponse)
def home():
    page = ROOT / "index.html"
    if not page.exists():
        raise HTTPException(404, "index.html не найден")
    return page.read_text(encoding="utf-8")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/api/admin/check")
def admin_check(x_admin_token: str | None = Header(default=None)):
    require_admin(x_admin_token)
    return {"ok": True}


@app.post("/api/admin/keys")
def create_key(payload: KeyRequest, x_admin_token: str | None = Header(default=None)):
    require_admin(x_admin_token)
    code = "HZ-" + secrets.token_hex(8).upper()
    now = datetime.now(timezone.utc)
    expiry = None if payload.days == 0 else (now + timedelta(days=payload.days)).isoformat()
    max_uses = 1 if payload.key_type == "paid" else payload.uses
    with db() as con:
        if payload.request_id:
            existing = con.execute("SELECT code, max_uses, uses FROM licenses WHERE request_id=?",
                                   (payload.request_id,)).fetchone()
            if existing:
                return {"key": existing["code"], "activations": existing["max_uses"] - existing["uses"]}
        con.execute("""
            INSERT INTO licenses(code,key_type,days,max_uses,uses,expires_at,note,request_id,created_at)
            VALUES(?,?,?,?,?,?,?,?,?)
        """, (code, payload.key_type, payload.days, max_uses, 0, expiry,
              payload.note[:500], payload.request_id, now.isoformat()))
    return {"key": code, "activations": max_uses}


@app.get("/api/admin/keys")
def list_keys(x_admin_token: str | None = Header(default=None)):
    require_admin(x_admin_token)
    with db() as con:
        rows = con.execute("SELECT code,key_type,days,max_uses,uses FROM licenses ORDER BY created_at DESC LIMIT 100").fetchall()
    return [dict(row) for row in rows]


@app.post("/api/activate")
def activate(payload: dict):
    key = str(payload.get("key", "")).strip().upper()
    device = str(payload.get("device_id", "")).strip()
    if not key or not device or len(device) > 200:
        raise HTTPException(400, "Введите корректный ключ")
    with db() as con:
        row = con.execute("SELECT * FROM licenses WHERE code=?", (key,)).fetchone()
        if not row:
            raise HTTPException(403, "Ключ не найден")
        if row["expires_at"] and datetime.now(timezone.utc) >= datetime.fromisoformat(row["expires_at"]):
            raise HTTPException(403, "Срок действия ключа истёк")
        if row["key_type"] == "paid":
            if row["device_id"] and row["device_id"] != device:
                raise HTTPException(403, "Ключ уже привязан к другому устройству")
            if not row["device_id"]:
                con.execute("UPDATE licenses SET device_id=? WHERE code=?", (device, key))
        else:
            if row["device_id"] == device:
                pass
            elif row["uses"] >= row["max_uses"]:
                raise HTTPException(403, "Лимит активаций ключа исчерпан")
            else:
                con.execute("UPDATE licenses SET uses=uses+1 WHERE code=?", (key,))
    return {"message": "Доступ успешно активирован.", "products": get_products()}


def get_products():
    with db() as con:
        rows = con.execute("SELECT name,file FROM products ORDER BY id DESC").fetchall()
    return [dict(row) for row in rows]


@app.get("/api/products")
def products(x_license_key: str | None = Header(default=None),
             x_device_id: str | None = Header(default=None)):
    license_from_headers(x_license_key, x_device_id)
    return get_products()


@app.post("/api/admin/products")
async def upload_product(name: str = Form(...), file: UploadFile = File(...),
                         x_admin_token: str | None = Header(default=None)):
    require_admin(x_admin_token)
    clean_name = name.strip()[:100]
    if not clean_name:
        raise HTTPException(400, "Укажите название материала")
    original = Path(file.filename or "upload.bin").name
    suffix = Path(original).suffix[:12]
    stored = f"{uuid.uuid4().hex}{suffix}"
    target = UPLOAD_DIR / stored
    total = 0
    try:
        with target.open("wb") as out:
            while chunk := await file.read(1024 * 1024):
                total += len(chunk)
                if total > 50 * 1024 * 1024:
                    raise HTTPException(413, "Файл больше 50 МБ")
                out.write(chunk)
    except Exception:
        target.unlink(missing_ok=True)
        raise
    with db() as con:
        con.execute("INSERT INTO products(name,file,created_at) VALUES(?,?,?)",
                    (clean_name, stored, datetime.now(timezone.utc).isoformat()))
    return {"message": "Материал опубликован."}


@app.get("/files/{filename}")
def download_file(filename: str, license_key: str, device_id: str):
    # Only serve a filename stored in the database; never accept arbitrary paths.
    license_from_headers(license_key, device_id)
    with db() as con:
        row = con.execute("SELECT name,file FROM products WHERE file=?", (filename,)).fetchone()
    if not row:
        raise HTTPException(404, "Материал не найден")
    path = UPLOAD_DIR / row["file"]
    if not path.is_file():
        raise HTTPException(404, "Файл отсутствует на сервере")
    return FileResponse(path, filename=path.name)
