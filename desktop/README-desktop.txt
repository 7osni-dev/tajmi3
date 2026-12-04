تجميع لويندوز (Electron)
- الواجهة نفسها: app/src/main/assets/index.html (بتنسخ لحالها وقت البناء، فأي تعديل على التطبيق بيوصل للكمبيوتر كمان).
- main.js: الشباك الرئيسي، أيقونة جنب الساعة (tray)، ويدجت سطح المكتب، تسجيل دخول جوجل عبر المتصفح.
- البناء: GitHub Actions "Build Windows app" -> tajmi3-setup.exe بصفحة Releases.
- تسجيل دخول جوجل على الكمبيوتر بيحتاج إضافة هالعنوان مرة وحدة بـ Google Cloud
  (Credentials -> نفس الـ Web client -> Authorized redirect URIs):
  http://127.0.0.1:47615/cb
- تجربة محلية: cd desktop && mkdir -p app && cp ../app/src/main/assets/index.html app/ && npm install && npm start
