# -*- coding: utf-8 -*-
"""
=====================================================================
 خادم تطبيق «Call You» — اضغط وتكلّم (Push-to-Talk)
 FastAPI + psycopg + PostgreSQL
=====================================================================
 فكرة التطبيق: قناة واحدة — تضغط زر الميكروفون وتتكلم، وكل أعضاء
 القناة يسمعون المقطع فوراً. الخادم يستقبل المقاطع الصوتية القصيرة
 ويوزّعها على بقية الأعضاء عبر الاستطلاع (polling).

 لا يوجد تسجيل ذاتي: حسابات المستخدمين ينشئها المسؤول فقط عبر
 نقاط /admin/users — بمفتاح الإدارة (X-Admin-Key) أو برمز جلسة
 مستخدم مسؤول (Authorization: Bearer).

---------------------------------------------------------------------
 التشغيل المحلي
---------------------------------------------------------------------
   pip install -r requirements.txt
   export DATABASE_URL="postgresql://USER:PASSWORD@HOST/DB"
   export ADMIN_KEY="اختر-مفتاح-سري-طويل"
   export SEED_ADMIN_USERNAME="admin"          # اختياري: بذرة أول مسؤول
   export SEED_ADMIN_PASSWORD="كلمة-سر-قوية"   # اختياري
   uvicorn main:app --host 0.0.0.0 --port 8000

   جرّب:  http://localhost:8000/        (فحص الصحة)
          http://localhost:8000/docs    (توثيق Swagger)

 لا تكتب رابط القاعدة ولا أي سر داخل الكود — متغيرات بيئة فقط.
=====================================================================
"""

import hashlib
import hmac
import os
import secrets
from contextlib import contextmanager
from datetime import date, datetime, time
from decimal import Decimal
from typing import Optional
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from fastapi import (Depends, FastAPI, File, Form, Header, HTTPException,
                     Query, UploadFile)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel

# ------------------------------------------------------------------
# الإعدادات — من متغيرات البيئة فقط، لا أسرار في الكود
# ------------------------------------------------------------------
DATABASE_URL = os.environ.get("DATABASE_URL", "")
ADMIN_KEY = os.environ.get("ADMIN_KEY", "")
SEED_ADMIN_USERNAME = os.environ.get("SEED_ADMIN_USERNAME", "").strip()
SEED_ADMIN_PASSWORD = os.environ.get("SEED_ADMIN_PASSWORD", "")

PBKDF2_ITERATIONS = 120_000          # نفس قيمة خادم «كل دنديط»
MAX_CLIP_BYTES = 2 * 1024 * 1024     # حد حجم المقطع الصوتي ~2MB
SESSION_DAYS = 30                    # صلاحية جلسة الدخول
ONLINE_SECONDS = 30                  # «متصل» = last_seen خلال 30 ثانية

app = FastAPI(title="Call You — Push-to-Talk API", version="1.0.0")
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"],
    allow_headers=["*"],
)


@contextmanager
def db():
    if not DATABASE_URL:
        raise HTTPException(500, "DATABASE_URL غير مضبوط على الخادم")
    conn = psycopg.connect(DATABASE_URL, row_factory=dict_row)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def clean(row: Optional[dict]) -> Optional[dict]:
    """تحويل UUID و Decimal والتاريخ لقيم JSON آمنة (نفس نمط كل دنديط)."""
    if row is None:
        return None
    out = {}
    for k, v in row.items():
        if isinstance(v, UUID):
            out[k] = str(v)
        elif isinstance(v, Decimal):
            out[k] = float(v)
        elif isinstance(v, (datetime, date, time)):
            out[k] = v.isoformat()
        else:
            out[k] = v
    return out


# ------------------------------------------------------------------
# كلمات المرور — PBKDF2 بنفس صيغة «كل دنديط»: pbkdf2$<salt_hex>$<dk_hex>
# ------------------------------------------------------------------
def _hash_password(password: str) -> str:
    """تجزئة كلمة المرور بـ PBKDF2 مع ملح عشوائي لكل مستخدم."""
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac(
        "sha256", (password or "").encode("utf-8"), salt,
        PBKDF2_ITERATIONS)
    return f"pbkdf2${salt.hex()}${dk.hex()}"


def _check_password(password: str, stored: Optional[str]) -> bool:
    """مقارنة آمنة زمنياً بين كلمة مرور مُدخلة وتجزئة محفوظة."""
    if not stored:
        return False
    try:
        scheme, salt_hex, hash_hex = stored.split("$", 2)
        if scheme != "pbkdf2":
            return False
        salt = bytes.fromhex(salt_hex)
    except Exception:
        return False
    dk = hashlib.pbkdf2_hmac(
        "sha256", (password or "").encode("utf-8"), salt,
        PBKDF2_ITERATIONS)
    return hmac.compare_digest(dk.hex(), hash_hex)


def _token_hash(token: str) -> str:
    """الجلسات تُحفظ مجزّأة (sha256) — الرمز نفسه لا يُخزّن أبداً."""
    return hashlib.sha256((token or "").encode("utf-8")).hexdigest()


# ------------------------------------------------------------------
# إنشاء الجداول + بذرة المسؤول — عند إقلاع الخادم
# ------------------------------------------------------------------
SCHEMA_SQL = """
-- gen_random_uuid() is built into PostgreSQL 13+; no extension needed
CREATE TABLE IF NOT EXISTS cu_users (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    username      text UNIQUE NOT NULL,
    display_name  text,
    password_hash text NOT NULL,
    role          text NOT NULL DEFAULT 'user'
                  CHECK (role IN ('admin', 'user')),
    is_active     boolean NOT NULL DEFAULT true,
    last_seen     timestamptz,
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS cu_sessions (
    token_hash text PRIMARY KEY,
    user_id    uuid NOT NULL REFERENCES cu_users(id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS cu_clips (
    id           bigserial PRIMARY KEY,
    user_id      uuid REFERENCES cu_users(id) ON DELETE SET NULL,
    username     text,
    display_name text,
    duration_ms  int,
    mime         text,
    audio        bytea,
    created_at   timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS cu_clips_id_idx ON cu_clips (id);
CREATE INDEX IF NOT EXISTS cu_sessions_user_idx ON cu_sessions (user_id);
"""


def init_db() -> None:
    """إنشاء الجداول (إن لم توجد) وبذر حساب المسؤول الأول من البيئة."""
    with db() as c, c.cursor() as cur:
        cur.execute(SCHEMA_SQL)
        if SEED_ADMIN_USERNAME and SEED_ADMIN_PASSWORD:
            cur.execute("SELECT 1 FROM cu_users WHERE username=%s",
                        (SEED_ADMIN_USERNAME,))
            if not cur.fetchone():
                cur.execute(
                    "INSERT INTO cu_users (username, display_name,"
                    " password_hash, role) VALUES (%s, %s, %s, 'admin')",
                    (SEED_ADMIN_USERNAME, SEED_ADMIN_USERNAME,
                     _hash_password(SEED_ADMIN_PASSWORD)))


@app.on_event("startup")
def _startup():
    """إنشاء الجداول عند الإقلاع — دون منع الإقلاع لو القاعدة غير
    متاحة مؤقتاً (ستُنشأ الجداول كسولاً عند أول طلب عبر ensure_schema)."""
    try:
        init_db()
    except Exception:
        pass


_schema_ready = False


def ensure_schema() -> None:
    global _schema_ready
    if _schema_ready:
        return
    init_db()
    _schema_ready = True


# ------------------------------------------------------------------
# المصادقة — Authorization: Bearer <token>
# ------------------------------------------------------------------
def _lookup_session_user(token: str) -> Optional[dict]:
    """البحث عن مستخدم الجلسة (صف خام) من رمز Bearer — None لو غير موجود
    أو منتهٍ. لا يتحقق من is_active/role؛ هذا قرار المُستدعي."""
    ensure_schema()
    with db() as c, c.cursor() as cur:
        cur.execute(
            "SELECT u.* FROM cu_sessions s JOIN cu_users u ON u.id=s.user_id "
            "WHERE s.token_hash=%s AND s.expires_at > now()",
            (_token_hash(token),))
        return cur.fetchone()


def _user_from_bearer(authorization: Optional[str]) -> dict:
    """استخراج مستخدم الجلسة من ترويسة Authorization أو رفع 401."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "تسجيل الدخول مطلوب")
    token = authorization[len("Bearer "):].strip()
    if not token:
        raise HTTPException(401, "تسجيل الدخول مطلوب")
    user = _lookup_session_user(token)
    if not user:
        raise HTTPException(401, "جلسة غير صالحة أو منتهية — سجّل الدخول مجدداً")
    return user


def require_user(authorization: Optional[str] = Header(default=None)) -> dict:
    """التحقق من رمز الجلسة: موجود، غير منتهٍ، والمستخدم نشط."""
    user = _user_from_bearer(authorization)
    if not user["is_active"]:
        raise HTTPException(403, "هذا الحساب معطّل — تواصل مع الإدارة")
    return clean(user)


def require_admin(x_admin_key: Optional[str] = Header(default=None)):
    """نقاط الإدارة محمية بمفتاح ADMIN_KEY في ترويسة X-Admin-Key."""
    if not ADMIN_KEY:
        raise HTTPException(503, "ADMIN_KEY غير مضبوط على الخادم")
    if x_admin_key != ADMIN_KEY:
        raise HTTPException(401, "مفتاح إدارة غير صحيح")
    return True


def require_admin_any(
        x_admin_key: Optional[str] = Header(default=None),
        authorization: Optional[str] = Header(default=None)) -> dict:
    """مصادقة الإدارة المزدوجة — تقبل أيّاً من:

    1) ترويسة X-Admin-Key مساوية لمتغير البيئة ADMIN_KEY، أو
    2) ترويسة Authorization: Bearer <token> لجلسة مستخدم نشط دوره admin
       (نفس منطق بحث الجلسة في require_user).

    الدلالات:
    - مفتاح صحيح ← OK ويُرجع {"via": "key"}.
    - ترويسة المفتاح موجودة لكن خاطئة ← 401 (حتى لو وُجد رمز أيضاً).
      لو ADMIN_KEY غير مضبوط فمسار المفتاح غير متاح أصلاً.
    - بدون مفتاح: رمز مفقود/غير صالح/منتهٍ ← 401؛ مستخدم غير نشط ← 403؛
      رمز صالح لكن الدور ليس admin ← 403.
    - نجاح الرمز يُرجع {"via": "token", "user": <قاموس المستخدم المنظّف>}
      حتى تطبّق النقاط حمايات إضافية (مثل قواعد التعطيل بالأسفل).
    """
    if x_admin_key is not None:
        if ADMIN_KEY and hmac.compare_digest(x_admin_key, ADMIN_KEY):
            return {"via": "key"}
        raise HTTPException(401, "مفتاح إدارة غير صحيح")
    # لا مفتاح: جرّب مسار رمز الجلسة
    user = _user_from_bearer(authorization)
    if not user["is_active"]:
        raise HTTPException(403, "هذا الحساب معطّل — تواصل مع الإدارة")
    if user["role"] != "admin":
        raise HTTPException(403, "صلاحية مسؤول مطلوبة")
    return {"via": "token", "user": clean(user)}


# ------------------------------------------------------------------
# نماذج الإدخال
# ------------------------------------------------------------------
class LoginIn(BaseModel):
    username: str
    password: str


class AdminUserIn(BaseModel):
    username: str
    password: str
    display_name: Optional[str] = None
    role: str = "user"


class ResetPasswordIn(BaseModel):
    new_password: str


class UpdateUserIn(BaseModel):
    display_name: Optional[str] = None
    role: Optional[str] = None


# ==================================================================
# الصحة
# ==================================================================
@app.get("/")
def health():
    return {"ok": True, "app": "call-you"}


# ==================================================================
# تسجيل الدخول
# ==================================================================
@app.post("/auth/login")
def login(b: LoginIn):
    ensure_schema()
    username = (b.username or "").strip()
    with db() as c, c.cursor() as cur:
        cur.execute("SELECT * FROM cu_users WHERE username=%s", (username,))
        user = cur.fetchone()
        if not user or not _check_password(b.password, user["password_hash"]):
            raise HTTPException(401, "اسم المستخدم أو كلمة المرور غير صحيحة")
        if not user["is_active"]:
            raise HTTPException(
                403, "هذا الحساب معطّل ولا يمكنه استخدام التطبيق — "
                     "تواصل مع الإدارة")
        token = secrets.token_urlsafe(32)
        cur.execute(
            "INSERT INTO cu_sessions (token_hash, user_id, expires_at) "
            "VALUES (%s, %s, now() + (%s || ' days')::interval)",
            (_token_hash(token), user["id"], str(SESSION_DAYS)))
        cur.execute("UPDATE cu_users SET last_seen=now() WHERE id=%s",
                    (user["id"],))
    return {"token": token, "username": user["username"],
            "display_name": user["display_name"], "role": user["role"]}


# ==================================================================
# المقاطع الصوتية
# ==================================================================
@app.post("/clips")
async def upload_clip(file: UploadFile = File(...),
                      duration_ms: int = Form(default=0),
                      user: dict = Depends(require_user)):
    data = await file.read()
    if len(data) > MAX_CLIP_BYTES:
        raise HTTPException(413, "المقطع الصوتي أكبر من الحد المسموح (2MB)")
    if not data:
        raise HTTPException(422, "ملف صوتي فارغ")
    with db() as c, c.cursor() as cur:
        cur.execute(
            "INSERT INTO cu_clips (user_id, username, display_name,"
            " duration_ms, mime, audio) VALUES (%s,%s,%s,%s,%s,%s)"
            " RETURNING id",
            (user["id"], user["username"], user["display_name"],
             duration_ms, file.content_type, psycopg.Binary(data)))
        clip_id = cur.fetchone()["id"]
    return {"id": clip_id}


@app.get("/clips/poll")
def poll_clips(after_id: int = Query(default=0),
               user: dict = Depends(require_user)):
    """مقاطع الآخرين بعد after_id — الأقدم أولاً والأحدث أخيراً."""
    with db() as c, c.cursor() as cur:
        cur.execute(
            "SELECT id, username, display_name, duration_ms, created_at "
            "FROM cu_clips WHERE id > %s AND user_id <> %s "
            "ORDER BY id ASC LIMIT 20",
            (after_id, user["id"]))
        return [clean(r) for r in cur.fetchall()]


@app.get("/clips/{clip_id}/audio")
def clip_audio(clip_id: int, user: dict = Depends(require_user)):
    with db() as c, c.cursor() as cur:
        cur.execute("SELECT audio, mime FROM cu_clips WHERE id=%s",
                    (clip_id,))
        r = cur.fetchone()
    if not r or r["audio"] is None:
        raise HTTPException(404, "مقطع غير موجود")
    return Response(content=bytes(r["audio"]),
                    media_type=r["mime"] or "application/octet-stream")


# ==================================================================
# الحضور وأعضاء القناة
# ==================================================================
@app.post("/presence")
def presence(user: dict = Depends(require_user)):
    with db() as c, c.cursor() as cur:
        cur.execute("UPDATE cu_users SET last_seen=now() WHERE id=%s",
                    (user["id"],))
    return {"ok": True}


@app.get("/channel/members")
def channel_members(user: dict = Depends(require_user)):
    with db() as c, c.cursor() as cur:
        cur.execute(
            "SELECT username, display_name, role, "
            "(last_seen IS NOT NULL AND last_seen > now() - (%s || ' seconds')"
            "::interval) AS online FROM cu_users WHERE is_active "
            "ORDER BY role DESC, username",
            (str(ONLINE_SECONDS),))
        return [clean(r) for r in cur.fetchall()]


# ==================================================================
# الإدارة — إنشاء الحسابات وتعديلها وتعطيلها
# المصادقة: require_admin_any — مفتاح X-Admin-Key أو رمز جلسة مسؤول.
#
# قواعد حماية التعطيل (في نقطة disable فقط):
# - عبر رمز جلسة مسؤول (via=token): لا يجوز للمسؤول تعطيل حسابه هو
#   (403)، ولا تعطيل مسؤول آخر (403) — تعطيل مسؤول آخر يتطلب المفتاح.
# - عبر مفتاح ADMIN_KEY (via=key): الحالتان مسموحتان.
# - التفعيل (enable) بلا حمايات إضافية.
# ==================================================================
@app.post("/admin/users")
def admin_create_user(b: AdminUserIn,
                      admin_ctx: dict = Depends(require_admin_any)):
    ensure_schema()
    username = (b.username or "").strip()
    if not username:
        raise HTTPException(422, "اسم المستخدم مطلوب")
    if len(b.password or "") < 4:
        raise HTTPException(422, "كلمة المرور 4 أحرف على الأقل")
    if b.role not in ("admin", "user"):
        raise HTTPException(422, "دور غير صالح: admin أو user")
    with db() as c, c.cursor() as cur:
        cur.execute("SELECT 1 FROM cu_users WHERE username=%s", (username,))
        if cur.fetchone():
            raise HTTPException(409, "اسم المستخدم موجود بالفعل")
        cur.execute(
            "INSERT INTO cu_users (username, display_name, password_hash,"
            " role) VALUES (%s,%s,%s,%s) RETURNING id, username,"
            " display_name, role, is_active, created_at",
            (username, (b.display_name or username).strip(),
             _hash_password(b.password), b.role))
        return clean(cur.fetchone())


@app.get("/admin/users")
def admin_list_users(admin_ctx: dict = Depends(require_admin_any)):
    ensure_schema()
    with db() as c, c.cursor() as cur:
        cur.execute(
            "SELECT id, username, display_name, role, is_active, last_seen,"
            " created_at FROM cu_users ORDER BY created_at")
        return [clean(r) for r in cur.fetchall()]


def _require_valid_user_id(user_id: str) -> None:
    """معرّف غير صالح الصيغة (ليس UUID) يُعامل كمستخدم غير موجود (404)
    بدل خطأ قاعدة بيانات 500."""
    try:
        UUID(str(user_id))
    except Exception:
        raise HTTPException(404, "مستخدم غير موجود")


def _set_user_active(user_id: str, active: bool) -> dict:
    _require_valid_user_id(user_id)
    with db() as c, c.cursor() as cur:
        cur.execute(
            "UPDATE cu_users SET is_active=%s WHERE id=%s RETURNING id,"
            " username, display_name, role, is_active",
            (active, user_id))
        r = cur.fetchone()
        if not r:
            raise HTTPException(404, "مستخدم غير موجود")
        if not active:
            # تعطيل المستخدم يلغي جلساته فوراً
            cur.execute("DELETE FROM cu_sessions WHERE user_id=%s",
                        (user_id,))
        return clean(r)


@app.post("/admin/users/{user_id}/disable")
def admin_disable_user(user_id: str,
                       admin_ctx: dict = Depends(require_admin_any)):
    """تعطيل مستخدم (يلغي جلساته فوراً).

    حمايات إضافية عند المصادقة برمز جلسة مسؤول (via=token) فقط:
    (أ) لا يمكن للمسؤول تعطيل حسابه هو ← 403.
    (ب) لا يمكن للمسؤول تعطيل مسؤول آخر ← 403 (يتطلب ADMIN_KEY).
    عبر مفتاح ADMIN_KEY (via=key) الحالتان مسموحتان.
    """
    ensure_schema()
    _require_valid_user_id(user_id)
    if admin_ctx.get("via") == "token":
        caller = admin_ctx.get("user") or {}
        if str(user_id) == str(caller.get("id")):
            raise HTTPException(
                403, "لا يمكنك تعطيل حسابك أنت عبر رمز الجلسة — "
                     "استخدم مفتاح الإدارة")
        # نحتاج دور الهدف: غير الموجود ← 404، ومسؤول آخر ← 403
        with db() as c, c.cursor() as cur:
            cur.execute("SELECT role FROM cu_users WHERE id=%s",
                        (user_id,))
            target = cur.fetchone()
        if not target:
            raise HTTPException(404, "مستخدم غير موجود")
        if target["role"] == "admin":
            raise HTTPException(
                403, "لا يمكن تعطيل مسؤول آخر عبر رمز الجلسة — "
                     "استخدم مفتاح الإدارة")
    return _set_user_active(user_id, False)


@app.post("/admin/users/{user_id}/enable")
def admin_enable_user(user_id: str,
                      admin_ctx: dict = Depends(require_admin_any)):
    ensure_schema()
    return _set_user_active(user_id, True)


@app.post("/admin/users/{user_id}/reset-password")
def admin_reset_password(user_id: str, b: ResetPasswordIn,
                         admin_ctx: dict = Depends(require_admin_any)):
    """إعادة تعيين كلمة مرور مستخدم — تلغي كل جلساته فوراً.
    متاحة بالمفتاح أو برمز مسؤول. 404 لو المستخدم غير موجود،
    و422 لو كلمة المرور الجديدة أقل من 4 أحرف."""
    ensure_schema()
    _require_valid_user_id(user_id)
    if len(b.new_password or "") < 4:
        raise HTTPException(422, "كلمة المرور 4 أحرف على الأقل")
    with db() as c, c.cursor() as cur:
        cur.execute(
            "UPDATE cu_users SET password_hash=%s WHERE id=%s RETURNING"
            " id, username, display_name, role, is_active, created_at",
            (_hash_password(b.new_password), user_id))
        r = cur.fetchone()
        if not r:
            raise HTTPException(404, "مستخدم غير موجود")
        # إعادة التعيين تلغي كل جلسات المستخدم الحالية
        cur.execute("DELETE FROM cu_sessions WHERE user_id=%s",
                    (user_id,))
        return clean(r)


@app.post("/admin/users/{user_id}/update")
def admin_update_user(user_id: str, b: UpdateUserIn,
                      admin_ctx: dict = Depends(require_admin_any)):
    """تعديل اسم العرض و/أو الدور — حقل واحد على الأقل مطلوب (وإلا 422).
    الدور يجب أن يكون admin أو user، واسم العرض غير فارغ بعد التشذيب.
    404 لو المستخدم غير موجود. تُرجع المستخدم بعد التعديل."""
    ensure_schema()
    _require_valid_user_id(user_id)
    if b.display_name is None and b.role is None:
        raise HTTPException(
            422, "حقل واحد على الأقل مطلوب: display_name أو role")
    sets, params = [], []
    if b.display_name is not None:
        display_name = b.display_name.strip()
        if not display_name:
            raise HTTPException(422, "اسم العرض لا يمكن أن يكون فارغاً")
        sets.append("display_name=%s")
        params.append(display_name)
    if b.role is not None:
        if b.role not in ("admin", "user"):
            raise HTTPException(422, "دور غير صالح: admin أو user")
        sets.append("role=%s")
        params.append(b.role)
    params.append(user_id)
    with db() as c, c.cursor() as cur:
        cur.execute(
            f"UPDATE cu_users SET {', '.join(sets)} WHERE id=%s RETURNING"
            " id, username, display_name, role, is_active, created_at",
            tuple(params))
        r = cur.fetchone()
        if not r:
            raise HTTPException(404, "مستخدم غير موجود")
        return clean(r)
