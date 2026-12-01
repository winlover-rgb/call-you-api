# -*- coding: utf-8 -*-
"""
=====================================================================
 بذرة حسابات تجريبية لتطبيق «Call You»
=====================================================================
 ينشئ 10 حسابات تجريبية: user1..user10، كلمة المرور «1234» للجميع،
 أسماء العرض «مستخدم 1» … «مستخدم 10»، والدور user.

 آمن لإعادة التشغيل: الحساب الموجود يُترك كما هو دون أي تعديل
 (INSERT ... ON CONFLICT (username) DO NOTHING).

 ⚠️ هذه حسابات تجريبية بكلمة مرور معروفة للجميع — يجب تغيير كلمات
 المرور أو تعطيل/حذف الحسابات قبل أي استخدام حقيقي.

 التشغيل:
   export DATABASE_URL="postgresql://USER:PASSWORD@HOST/DB"
   python seed_demo_users.py
=====================================================================
"""

import os
import sys

import psycopg

# إعادة استخدام نفس التجزئة ونفس إنشاء الجداول من main.py
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from main import SCHEMA_SQL, _hash_password  # noqa: E402

DEMO_PASSWORD = "1234"
DEMO_USERS = [
    (f"user{i}", f"مستخدم {i}") for i in range(1, 11)
]


def main() -> None:
    database_url = os.environ.get("DATABASE_URL", "")
    if not database_url:
        raise SystemExit("DATABASE_URL غير مضبوط — اضبطه قبل التشغيل")
    created, skipped = 0, 0
    with psycopg.connect(database_url) as conn, conn.cursor() as cur:
        cur.execute(SCHEMA_SQL)  # إنشاء الجداول إن لم تكن موجودة
        for username, display_name in DEMO_USERS:
            cur.execute(
                "INSERT INTO cu_users (username, display_name,"
                " password_hash, role) VALUES (%s, %s, %s, 'user') "
                "ON CONFLICT (username) DO NOTHING",
                (username, display_name, _hash_password(DEMO_PASSWORD)))
            if cur.rowcount:
                created += 1
            else:
                skipped += 1
        conn.commit()
    print(f"تم: أُنشئ {created} حساباً جديداً، وتُرك {skipped} "
          f"حساباً موجوداً كما هو.")


if __name__ == "__main__":
    main()
