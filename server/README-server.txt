سيرفر tajmi3 (تسجيل دخول جوجل + مزامنة البيانات)
================================================

التركيب على اللينكس:
  git clone https://github.com/7osni-dev/tajmi3
  cd tajmi3/server
  ./install.sh

بعدين الوصول من برّا (Tailscale Funnel، مجاني، بدون دومين):
  curl -fsSL https://tailscale.com/install.sh | sh
  sudo tailscale up
  sudo tailscale funnel --bg 8787
بيطلعلك عنوان https://....ts.net  ← هاد اللي بنحطه بالتطبيق.

الإيميلات المسموحة:  nano .env  ثم  sudo systemctl restart tajmi3
حالة السيرفر:       sudo systemctl status tajmi3
السجل:              journalctl -u tajmi3 -f
تحديث السيرفر:      من التطبيق (المالك بس): لوحة المطور ← الخادم ← تحديث وإعادة تشغيل. أو باليد:
                    git pull && .venv/bin/pip install -r requirements.txt && sudo systemctl restart tajmi3
النسخ الاحتياطي:     يومياً الساعة 3:30 بمجلد backups (آخر 14 نسخة). كل نسخة بتنفتح وبتنفحص قبل ما تنحسب.
                    نسخة ثانية على قرص تاني (فلاشة مثلاً): BACKUP_COPY_DIR=/المسار بملف .env
التنبيه عند العطل:   GitHub بيفحص كل ساعة (.github/watch.sh) وبيبعت إيميل إذا الخادم أو الموقع أو النسخ وقفت

إعدادات ملف .env (بعد أي تعديل: sudo systemctl restart tajmi3):
- AI_KEY            مفتاح tajmi3 AI (من Groq أو OpenRouter). بيضل على هالجهاز بس، ومش موجود بالتطبيق.
- AI_USER_DAILY     كم سؤال باليوم لكل حساب (40)   AI_TOTAL_DAILY  لكل الناس مع بعض (800)
- SIGNUP            open = أي حساب جوجل بيقدر يسجّل، closed = بس اللي عندهم حساب من قبل
- DEV_EMAILS        إيميل المالك (أو أكثر، بينهم فاصلة): معه كل وضع المطور، وهو بس اللي بيختار المشرفين والمجرّبين من جوّا التطبيق.
- GITHUB_TOKEN      بس إذا صار المستودع خاص: مفتاح قراءة لهذا المستودع وحده، عشان السيرفر يجيب النسخ التجريبية.
                    فاضي = ولا حدا. الأعداد بدون أسماء أو إيميلات، وبتشمل بس اللي مسجلين دخول.
- ALLOWED_EMAILS    إذا حطيت إيميلات، بس هدول بيقدروا يدخلوا

استرجاع نسخة احتياطية:
  sudo systemctl stop tajmi3
  cp backups/tajmi3-<التاريخ>.db data/tajmi3.db && rm -f data/tajmi3.db-wal data/tajmi3.db-shm
  sudo systemctl start tajmi3
  (نسخة قديمة بترجّع كمان حسابات انحذفت بعدها: احذفها مرة ثانية)

الأمان:
- السيرفر بيتحقق من توقيع جوجل بنفسه، ومن إن التوكن لتطبيقك، ومن إيميلك بالقائمة.
- بس تطبيقاتنا (أندرويد وويندوز وإضافة كروم) بتقدر تكلّم السيرفر من صفحة، وفي حد لعدد الطلبات.
- إذا جهازين عدّلوا بنفس الوقت السيرفر بيرفض الكتابة فوق نسخة ما شافها الجهاز، والتطبيق بيدمجهم.
- مكتبات السيرفر مثبّتة بأرقامها وبصماتها بـ requirements.txt (المصدر requirements.in).
- مفتاح الجلسات بيتولّد لحاله بـ data/session.key (لا ترفعه ولا تشاركه).
