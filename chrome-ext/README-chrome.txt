إضافة كروم لتجميع
==================
نفس صفحة التطبيق (app/src/main/assets/index.html) بتنبني كنافذة صغيرة 400×600 بتطلع من أيقونة الإضافة.
- build.js: بيطلّع السكربت من الصفحة لملف app.js (كروم ما بيسمح بسكربت جوّا الصفحة) وبيجمع الإضافة.
- bridge.js: window.TajmiExt (تسجيل الدخول بجوجل عن طريق chrome.identity، وإرسال الحالة لعامل الخلفية).
- sw.js: النسبة على الأيقونة، رفع التعديلات للسيرفر حتى لو انسكّرت النافذة، وتحديث النسبة كل ربع ساعة.
- manifest.json فيه "key" ثابت، فرقم الإضافة دايماً mpjgcngmgfnjngoihfcknbhaionkkcji
  وعنوان الرجوع لجوجل: https://mpjgcngmgfnjngoihfcknbhaionkkcji.chromiumapp.org/
  (لازم يكون مضاف بـ Authorized redirect URIs بـ OAuth client تاع tajmi3-web).

تجربة محلية:  node chrome-ext/build.js build/tajmi3-chrome  ثم Load unpacked على build/tajmi3-chrome
