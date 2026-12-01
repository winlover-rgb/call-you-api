# خادم تطبيق «Call You» — اضغط وتكلّم (Push-to-Talk)

خادم FastAPI + PostgreSQL لقناة صوتية واحدة: المستخدم يضغط زر الميكروفون
ويتكلّم، والمقطع القصير يصل لبقية أعضاء القناة ويسمعونه.

## متغيرات البيئة

| المتغير | مطلوب؟ | الوصف |
|---|---|---|
| `DATABASE_URL` | نعم | رابط اتصال PostgreSQL (مثل رابط Neon الـ pooled). لا يُكتب داخل الكود أبداً. |
| `ADMIN_KEY` | نعم | مفتاح سري طويل يُرسل في ترويسة `X-Admin-Key` لعمليات الإدارة فقط. |
| `SEED_ADMIN_USERNAME` | اختياري | اسم مستخدم أول مسؤول يُنشأ تلقائياً عند أول إقلاع (إن لم يكن موجوداً). |
| `SEED_ADMIN_PASSWORD` | اختياري | كلمة مرور أول مسؤول. |

الجداول تُنشأ تلقائياً عند إقلاع الخادم (`CREATE TABLE IF NOT EXISTS`)
وكلها ببادئة `cu_`: ‏`cu_users` و`cu_sessions` و`cu_clips` — لذلك يمكن
مشاركة نفس قاعدة البيانات مع مشاريع أخرى دون تعارض.

## التشغيل المحلي

```bash
cd server
pip install -r requirements.txt

export DATABASE_URL="postgresql://USER:PASSWORD@HOST/DB"
export ADMIN_KEY="اختر-مفتاح-سري-طويل"
export SEED_ADMIN_USERNAME="admin"
export SEED_ADMIN_PASSWORD="كلمة-سر-قوية"

uvicorn main:app --host 0.0.0.0 --port 8000
```

- فحص الصحة: `http://localhost:8000/`
- التوثيق التفاعلي: `http://localhost:8000/docs`

## الحسابات: الإدارة فقط — لا يوجد تسجيل ذاتي

لا توجد نقطة تسجيل مفتوحة. المسؤول وحده ينشئ الحسابات:

```bash
# إنشاء مستخدم
curl -X POST http://localhost:8000/admin/users \
  -H "X-Admin-Key: $ADMIN_KEY" -H "Content-Type: application/json" \
  -d '{"username":"ahmed","password":"1234","display_name":"أحمد","role":"user"}'

# قائمة المستخدمين (بدون تجزئات كلمات المرور)
curl http://localhost:8000/admin/users -H "X-Admin-Key: $ADMIN_KEY"

# تعطيل / تفعيل مستخدم (التعطيل يلغي جلساته فوراً)
curl -X POST http://localhost:8000/admin/users/<USER_ID>/disable -H "X-Admin-Key: $ADMIN_KEY"
curl -X POST http://localhost:8000/admin/users/<USER_ID>/enable  -H "X-Admin-Key: $ADMIN_KEY"
```

كلمات المرور تُحفظ مجزّأة بـ PBKDF2 بالصيغة `pbkdf2$<salt>$<hash>`
(نفس نظام «كل دنديط»)، ورموز الجلسات تُحفظ مجزّأة بـ SHA-256 فقط
وصالحة 30 يوماً. المستخدم المعطّل لا يستطيع تسجيل الدخول (403)
وتُرفض رموزه الحالية أيضاً.

## حسابات تجريبية (للتجربة فقط)

ملف `seed_demo_users.py` ينشئ 10 حسابات تجريبية: `user1` … `user10`،
كلمة المرور **`1234`** للجميع، وأسماء العرض «مستخدم 1» … «مستخدم 10»:

```bash
export DATABASE_URL="postgresql://USER:PASSWORD@HOST/DB"
python seed_demo_users.py
```

السكربت آمن لإعادة التشغيل (الحسابات الموجودة تُترك كما هي).

> ⚠️ **تحذير:** هذه حسابات تجريبية بكلمة مرور معروفة للجميع.
> **يجب تغيير كلمات المرور — أو تعطيل هذه الحسابات أو حذفها —
> قبل أي استخدام حقيقي للتطبيق.**

## ملخص النقاط (Endpoints)

كل نقاط التطبيق (عدا الدخول) تتطلب ترويسة:
`Authorization: Bearer <token>`

| الطريقة والمسار | الوصف |
|---|---|
| `GET /` | فحص الصحة: `{"ok":true,"app":"call-you"}` |
| `POST /auth/login` | دخول بـ `{username, password}` → `{token, username, display_name, role}` |
| `POST /clips` | رفع مقطع صوتي (multipart: حقل `file` + `duration_ms`) — الحد ~2MB وإلا 413 |
| `GET /clips/poll?after_id=N` | مقاطع **الآخرين** بعد N (حتى 20، الأقدم أولاً) |
| `GET /clips/{id}/audio` | تنزيل الصوت الخام بنوع MIME المحفوظ |
| `POST /presence` | تحديث «آخر ظهور» للمتصل |
| `GET /channel/members` | كل المستخدمين النشطين؛ `online` = ظهر خلال 30 ثانية |
| `POST /admin/users` | (X-Admin-Key) إنشاء مستخدم — 409 لو الاسم موجود |
| `GET /admin/users` | (X-Admin-Key) قائمة المستخدمين |
| `POST /admin/users/{id}/disable` | (X-Admin-Key) تعطيل مستخدم |
| `POST /admin/users/{id}/enable` | (X-Admin-Key) إعادة تفعيل مستخدم |

## ملفات النشر (جاهزة، لم تُنشر بعد)

- `api/index.py` — نقطة دخول Vercel (تغلّف التطبيق وتحذف بادئة المسار).
- `vercel.json` — ‏`{}` (توجيه Vercel الأصلي للباك إند).
- `Procfile` — ‏`web: uvicorn main:app --host 0.0.0.0 --port $PORT`
