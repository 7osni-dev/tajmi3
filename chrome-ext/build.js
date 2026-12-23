// يبني إضافة كروم من صفحة التطبيق المشتركة:
//   node chrome-ext/build.js <out-dir>
// كروم (Manifest V3) ما بيسمح بسكربت جوّا الصفحة، فمنطلّع السكربت لملف app.js
const fs = require('fs'), path = require('path');
const root = path.join(__dirname, '..');
const out = path.resolve(process.argv[2] || path.join(root, 'build', 'chrome-ext'));
const version = process.argv[3] || '';
fs.rmSync(out, { recursive: true, force: true });
fs.mkdirSync(path.join(out, 'icons'), { recursive: true });

let html = fs.readFileSync(path.join(root, 'app/src/main/assets/index.html'), 'utf8');
// the trial-version starter: trials are pages with inline code, which an extension may not run
html = html.replace(/<script nonce="t3" data-boot>[\s\S]*?<\/script>\n?/, '');
const re = /<script nonce="t3">([\s\S]*?)<\/script>/g;
const scripts = [...html.matchAll(re)];
if (scripts.length !== 1) throw new Error('expected exactly one inline <script>, found ' + scripts.length);
fs.writeFileSync(path.join(out, 'app.js'), scripts[0][1]);
html = html.replace(re, '<script src="bridge.js"></script>\n<script src="app.js"></script>');
html = html
  .replace(/<link rel="manifest"[^>]*>\n?/, '')
  .replace(/<link rel="apple-touch-icon"[^>]*>\n?/, '')
  .replace(/<link rel="icon"[^>]*>/, '<link rel="icon" type="image/png" href="icons/icon32.png">')
  .replace('</head>', '<link rel="stylesheet" href="ext.css">\n</head>')
  .replace(/<title>[^<]*<\/title>/, '<title>tajmi3</title>');
if (/\son[a-z]+=["']/i.test(html.replace(/<svg[\s\S]*?<\/svg>/g, ''))) console.warn('warning: inline event handler found; Chrome will block it');
fs.writeFileSync(path.join(out, 'app.html'), html);

for (const f of ['bridge.js', 'sw.js', 'ext.css']) fs.copyFileSync(path.join(__dirname, f), path.join(out, f));
fs.copyFileSync(path.join(root, 'desktop/reminder.js'), path.join(out, 'reminder.js'));
for (const f of fs.readdirSync(path.join(__dirname, 'icons'))) fs.copyFileSync(path.join(__dirname, 'icons', f), path.join(out, 'icons', f));
const m = JSON.parse(fs.readFileSync(path.join(__dirname, 'manifest.json'), 'utf8'));
if (version) { m.version = version; m.version_name = version.split('.').slice(0, 2).join('.'); }
fs.writeFileSync(path.join(out, 'manifest.json'), JSON.stringify(m, null, 2));
console.log('built', out, 'version', m.version);
