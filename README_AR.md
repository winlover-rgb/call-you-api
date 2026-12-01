# خادم تطبيق «Call You» — اضغط وتكلّم (Push-to-Talk)

خادم FastAPI + PostgreSQL لقناة صوتية واحدة: المستخدم يضغط زر الميكروفون
ويتكلّم، والمقطع القصير يصل لبقية أعضاء القناة ويسمعونه.

## متغيرات البيئة

| المتغير | مطلوب؟ | الوصف |
|---|---|---|
| `DATABASE_URL` | نعم | رابط اتصال PostgreSQL (مثل رابط Neon الـ pooled). لا يُكتب داخل الكود أبداً. |
| `ADMIN_KEY` | نعم | مفتاح سري طويل يُرسل في ترويسة `X-Admin-Key` لعمليات الإدارة (أو رمز جلسة مسؤول — انظر «مصادقة الإدارة المزدوجة»). |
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

## مصادقة الإدارة المزدوجة (كل نقاط `/admin/*`)

كل نقاط الإدارة تقبل **أيّاً من** طريقتين (`require_admin_any`):

1. **مفتاح الإدارة:** ترويسة `X-Admin-Key: $ADMIN_KEY`.
2. **رمز جلسة مسؤول:** ترويسة `Authorization: Bearer <token>` حيث
   الجلسة تخص مستخدماً **نشطاً** دوره `admin` (نفس رمز تسجيل الدخول).

قواعد الأخطاء:

| الحالة | الرد |
|---|---|
| مفتاح صحيح | OK |
| ترويسة `X-Admin-Key` موجودة لكن خاطئة | `401` |
| بدون مفتاح: رمز مفقود / غير صالح / منتهٍ | `401` |
| بدون مفتاح: رمز صالح لكن المستخدم معطّل | `403` |
| بدون مفتاح: رمز صالح لكن الدور ليس `admin` | `403` |

> لو `ADMIN_KEY` غير مضبوط على الخادم فمسار المفتاح غير متاح، ويبقى
> مسار رمز المسؤول وحده.

أمثلة بنفس العمليات لكن برمز مسؤول (بدل المفتاح):

```bash
# دخول المسؤول أولاً للحصول على الرمز
TOKEN=$(curl -s -X POST http://localhost:8000/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"<كلمة-سر-المسؤول>"}' | python3 -c "import sys,json;print(json.load(sys.stdin)['token'])")

# قائمة المستخدمين برمز المسؤول
curl http://localhost:8000/admin/users -H "Authorization: Bearer $TOKEN"
```

### إعادة تعيين كلمة المرور

`POST /admin/users/<USER_ID>/reset-password` — الجسم
`{"new_password":"..."}` (4 أحرف على الأقل وإلا `422`). تُحدَّث
التجزئة وتُحذف **كل جلسات** ذلك المستخدم فوراً. `404` لو المستخدم
غير موجود. متاحة بالمفتاح أو برمز مسؤول.

```bash
curl -X POST http://localhost:8000/admin/users/<USER_ID>/reset-password \
  -H "X-Admin-Key: $ADMIN_KEY" -H "Content-Type: application/json" \
  -d '{"new_password":"newpass123"}'

# أو برمز مسؤول:
curl -X POST http://localhost:8000/admin/users/<USER_ID>/reset-password \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"new_password":"newpass123"}'
```

### تعديل مستخدم (اسم العرض / الدور)

`POST /admin/users/<USER_ID>/update` — الجسم فيه حقل واحد على الأقل
من `{"display_name":"...", "role":"admin|user"}` (جسم فارغ ← `422`،
دور غير صالح ← `422`، اسم عرض فارغ بعد التشذيب ← `422`، مستخدم غير
موجود ← `404`). تُرجع المستخدم بعد التعديل:
`{id, username, display_name, role, is_active, created_at}`.

```bash
curl -X POST http://localhost:8000/admin/users/<USER_ID>/update \
  -H "X-Admin-Key: $ADMIN_KEY" -H "Content-Type: application/json" \
  -d '{"display_name":"اسم جديد","role":"admin"}'

# أو برمز مسؤول:
curl -X POST http://localhost:8000/admin/users/<USER_ID>/update \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"display_name":"اسم جديد"}'
```

### قواعد حماية التعطيل

نقطة `POST /admin/users/<USER_ID>/disable` فيها حمايات إضافية عند
المصادقة **برمز جلسة مسؤول** فقط:

- المسؤول **لا يستطيع تعطيل حسابه هو** ← `403`.
- المسؤول **لا يستطيع تعطيل مسؤول آخر** ← `403` — تعطيل مسؤول آخر
  يتطلب مفتاح الإدارة `X-Admin-Key`.

عبر مفتاح الإدارة الحالتان مسموحتان. التفعيل (`enable`) بلا حمايات
إضافية بأي طريقة مصادقة.

كلمات المرور تُحفظ مجزّأة بـ PBKDF2 بالصيغة `pbkdf2$<salt>$<hash>`
(نفس نظام «كل دنديط»)، ورموز الجلسات تُحفظ مجزّأة بـ SHA-256 فقط
وصالحة 30 يوماً. المستخدم المعطّل لا يستطيع تسجيل الدخول (403)
وتُرفض رموزه الحالية أيضاً.

## حسابات تجريبية (للتجربة فقط)

ملف `seed_demo_users.py` ينشئ 10 حسابات تجريبية: `user1` … `user10`،
كلمة المرور **`1234`** للجميع، وأسماء العرض "User 1" … "User 10":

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
| `POST /admin/users` | (إدارة: مفتاح أو رمز مسؤول) إنشاء مستخدم — 409 لو الاسم موجود |
| `GET /admin/users` | (إدارة: مفتاح أو رمز مسؤول) قائمة المستخدمين |
| `POST /admin/users/{id}/disable` | (إدارة) تعطيل مستخدم — برمز مسؤول: لا لنفسك ولا لمسؤول آخر (403) |
| `POST /admin/users/{id}/enable` | (إدارة) إعادة تفعيل مستخدم |
| `POST /admin/users/{id}/reset-password` | (إدارة) إعادة تعيين كلمة المرور `{new_password}` — تحذف كل جلسات المستخدم |
| `POST /admin/users/{id}/update` | (إدارة) تعديل `{display_name?, role?}` — حقل واحد على الأقل، وتُرجع المستخدم المحدّث |

## ملفات النشر (جاهزة، لم تُنشر بعد)

- `api/index.py` — نقطة دخول Vercel (تغلّف التطبيق وتحذف بادئة المسار).
- `vercel.json` — ‏`{}` (توجيه Vercel الأصلي للباك إند).
- `Procfile` — ‏`web: uvicorn main:app --host 0.0.0.0 --port $PORT`
