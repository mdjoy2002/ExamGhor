# Bangla MCQ Exam - Django

Django admin panel থেকে Exam তৈরি এবং publish করা যাবে। ছাত্ররা Exam Code দিয়ে ওয়েবসাইট থেকে পরীক্ষা দিতে পারবে।

## লোকাল রান

```bash
py -3 -m pip install -r requirements.txt
py -3 manage.py migrate
py -3 manage.py createsuperuser
py -3 manage.py runserver
```

- Admin: `http://127.0.0.1:8000/admin/`
- Student: `http://127.0.0.1:8000/join/`
- User guide: `http://127.0.0.1:8000/guide/`

## Exam Code অনুরোধ

শিক্ষার্থী হোমপেজের **কোডের জন্য অনুরোধ করুন** লিংক থেকে প্রকাশিত পরীক্ষা বেছে নিয়ে নাম ও ইমেইল দিয়ে অনুরোধ জমা দিতে পারবে। রোল/ID ঐচ্ছিক। অনুরোধ জমা হলেই code পাঠানো হয় না।

Admin panel-এর **Exam Code অনুরোধসমূহ** তালিকায় pending অনুরোধ নির্বাচন করে **নির্বাচিত অনুরোধে পরীক্ষার code পাঠিয়ে অনুমোদন করুন** action চালান। ইমেইল পাঠানো সফল হলে অনুরোধটি “কোড পাঠানো হয়েছে” হিসেবে দেখাবে। বাস্তব ইমেইল ডেলিভারির জন্য `.env`-এ SMTP email configuration থাকতে হবে।

Exam Code, পরীক্ষার ফলাফল এবং FAQ reply—সব outgoing email-এ Exam Ghor-এর branded HTML layout ও plain-text fallback থাকে।

## সব শ্রেণিতে একই বিষয় যোগ করা

Admin panel-এর **বিষয়সমূহ → বিষয় যোগ করুন** থেকে শ্রেণি, বিষয়ের নাম ও ক্রম দিন। **আরও শ্রেণিতে একই বিষয় যোগ করুন** থেকে এক বা একাধিক শ্রেণি বাছাই করলে নির্বাচিত শ্রেণির পাশাপাশি সেগুলোতেও বিষয়টি তৈরি হবে। **সব শ্রেণিতে বিষয়টি যোগ করুন** checkbox দিলে সব শ্রেণিতে তৈরি হবে। কোনো শ্রেণিতে একই নামের বিষয় আগে থেকে থাকলে সেটি duplicate হবে না।

Admin panel-এর **চ্যাপ্টারসমূহ → চ্যাপ্টার যোগ করুন** থেকে একটি বিষয় বেছে নিয়ে **সব শ্রেণির একই বিষয়ের অধীনে যোগ করুন** checkbox নির্বাচন করলে, যেসব শ্রেণিতে ওই একই নামের বিষয় আছে সেখানে chapter যোগ হবে। আগে থেকে থাকা chapter duplicate হবে না।

## Visitor stats ও IP log

Footer-এ Today, Yesterday, Month, Year, Total এবং Online-এর unique-IP summary দেখায়। Tracking চালুর পরের request থেকেই count শুরু হয়; আগের traffic-এর তথ্য backfill করা যাবে না। IP তালিকা Django Admin-এর **দর্শনার্থীদের IP লগ** থেকে দেখা যাবে; এটি public page-এ দেখানো হয় না।

Default-এ IP লগ অনির্দিষ্টকাল রাখা হয় (`DJANGO_VISITOR_LOG_RETENTION_DAYS=0`), তাই exact lifetime unique-IP count পাওয়া যায়। সীমিত রাখতে positive দিনের সংখ্যা দিন। Online সময় `DJANGO_VISITOR_ONLINE_MINUTES` দিয়ে বদলানো যায় (default 5)। Reverse proxy client IP-এর বদলে proxy IP দিলে এবং proxy `X-Forwarded-For` নিরাপদভাবে normalize করলে তবেই `DJANGO_TRUST_X_FORWARDED_FOR=1` দিন; অন্যথায় default `0` রাখুন।

## FAQ প্রশ্নের উত্তর

শিক্ষার্থী header-এর **প্রশ্ন করুন** লিংক বা ব্যবহারবিধির FAQ অংশ থেকে নাম, ইমেইল ও প্রশ্ন পাঠাতে পারবে। Admin panel-এর **FAQ প্রশ্নসমূহ** থেকে প্রশ্ন খুলে উত্তর লিখে Save করুন। এরপর তালিকায় ফিরে প্রশ্নটি নির্বাচন করে **নির্বাচিত প্রশ্নের উত্তর ইমেইলে পাঠিয়ে সম্পন্ন করুন** action চালালে উত্তর ইমেইলে যাবে। ইমেইল পাঠানো সফল না হলে প্রশ্নটি pending থাকবে। একই অনুরোধে একবারই উত্তর পাঠানো যায়; পরের প্রশ্নের জন্য শিক্ষার্থী নতুন অনুরোধ পাঠাবে।

## Django Admin এ প্রশ্নের ফরম্যাট

Admin-এর **প্রশ্ন** field-এ এই format paste করুন:

```text
১. প্রশ্ন লেখা
ক. প্রথম অপশন
খ. দ্বিতীয় অপশন
গ. তৃতীয় অপশন
ঘ. চতুর্থ অপশন
```

**উত্তরমালা** field-এ লিখুন:

```text
১-ক
২-খ
```

## PythonAnywhere Deploy

1. GitHub-এ project push করে PythonAnywhere-এর Bash console থেকে clone করুন।
2. Bash console-এ virtual environment তৈরি করে dependency install করুন:

   ```bash
   mkvirtualenv --python=/usr/bin/python3.12 examghor
   cd ~/ExamGhor
   pip install -r requirements.txt
   cp .env.example .env
   ```

   PDF তৈরিতে Chromium থাকলে সেটি ব্যবহার হবে; Chromium না থাকলে ReportLab বিকল্প renderer চালাবে। তাই PythonAnywhere Free account-এ browser download করতে হবে না। Bengali PDF text shaping-এর জন্য `uharfbuzz` এবং `fonts/kalpurush.ttf` ফাইলটি deployment-এ থাকতে হবে।

3. `.env`-এ `DJANGO_SECRET_KEY`-এর জন্য নতুন random key, `DJANGO_ALLOWED_HOSTS`-এ আপনার PythonAnywhere domain এবং SMTP details বসান। `.env` Git-এ ignore করা আছে—এটি GitHub-এ push করবেন না।
4. PythonAnywhere Web tab-এ Manual Configuration দিয়ে web app তৈরি করে virtualenv হিসেবে `examghor` নির্বাচন করুন।
5. Web tab-এর WSGI configuration file-এ Django section-এ project path-টি `manage.py`-এর directory-তে এবং settings module-টি `examproject.settings`-এ সেট করুন। Save করার পর Bash console-এ migrate ও static collect করুন:

   ```bash
   python manage.py migrate
   python manage.py collectstatic --noinput
   python manage.py createsuperuser
   ```

6. Web tab-এ static files mapping যোগ করুন: URL `/static/` → project-এর `staticfiles` directory। তারপর web app **Reload** করুন।

`DJANGO_SECRET_KEY` তৈরি করতে চালান:

```bash
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

`.env`-এর values `settings.py`-তে `python-dotenv` দিয়ে load হয়, তাই web app ও management commands দুটোতেই পাওয়া যাবে। Environment variables সম্পর্কে PythonAnywhere-এর [official guide](https://help.pythonanywhere.com/pages/EnvironmentVariables/) দেখুন।

SQLite database, uploaded `media/` এবং `.env` GitHub-এ অন্তর্ভুক্ত নয়। নতুন deployment-এ `migrate` ও `createsuperuser` চালিয়ে data তৈরি করুন। আগের exam বা uploaded image রাখতে চাইলে database ও media আলাদাভাবে secure উপায়ে transfer করুন।

PDF তৈরির জন্য Chromium ঐচ্ছিক। Chromium অনুপস্থিত হলে ReportLab fallback ব্যবহার হয়; fallback PDF-এর layout browser-rendered PDF থেকে কিছুটা আলাদা হতে পারে।

## Render/Railway/অন্যান্য Python Hosting

- Build command: `pip install -r requirements.txt && python manage.py collectstatic --noinput`
- Start command: `gunicorn examproject.wsgi:application`
- ৮০০০ বা প্ল্যাটফর্ম প্রদত্ত PORT নয়, Gunicorn চালাতে উপরের Start command যথেষ্ট।
- PDF তৈরির জন্য Chromium ঐচ্ছিক। Chromium ইনস্টল না থাকলে ReportLab fallback ব্যবহার হয়; fallback PDF-এর layout browser-rendered PDF থেকে কিছুটা আলাদা হতে পারে।

## ফলাফল ইমেইল

পরীক্ষার পেজে নাম বাধ্যতামূলক; রোল/ID ও ইমেইল ঐচ্ছিক। ইমেইল দিলে ফলাফল, প্রাপ্ত নম্বর এবং History Code পাঠানো হবে। ইমেইল না দিলেও পরীক্ষা জমা হবে, ফলাফল সঙ্গে সঙ্গে দেখাবে এবং History Code result page-এ পাওয়া যাবে।

SMTP চালু করতে `.env.example`-কে `.env` করে actual values দিন, অথবা hosting provider-এর environment-variable settings ব্যবহার করুন:

```text
DJANGO_EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
DJANGO_EMAIL_HOST=smtp.example.com
DJANGO_EMAIL_PORT=587
DJANGO_EMAIL_HOST_USER=your-email@example.com
DJANGO_EMAIL_HOST_PASSWORD=your-app-password
DJANGO_EMAIL_USE_TLS=1
DJANGO_DEFAULT_FROM_EMAIL=Exam Ghor <your-email@example.com>
```

## প্রশ্ন ফরম্যাট

```text
১. বাংলাদেশের রাজধানী কোনটি?
ক. ঢাকা
খ. চট্টগ্রাম
গ. রাজশাহী
ঘ. খুলনা
২. ২ + ২ = কত?
ক. ৩
খ. ৪
গ. ৫
ঘ. ৬
```

উত্তরমালা:

```text
১-ক
২-খ
```

চিত্রযুক্ত প্রশ্নের Admin-এ **প্রশ্নের চিত্রসমূহ** inline section থেকে `প্রশ্ন নম্বর` ও চিত্র upload করুন। প্রশ্নের মধ্যে `[৫]`, `[ছবি ৫]` অথবা `ছবি ৫` marker লিখলেও ওই নম্বর সনাক্ত হবে।

অপশনগুলো পৃথক লাইনে বা একই লাইনে একসাথে থাকতে পারে।
