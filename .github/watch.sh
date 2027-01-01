#!/usr/bin/env bash
# Is tajmi3 working? Run again and again by .github/workflows/watch.yml.
# When something is wrong it opens ONE issue assigned to the owner, so GitHub sends them an email; it adds nothing
# while the same thing stays broken, and closes the issue when everything works again.
# The repository is public: say only what is broken, never an address, a name or an answer from the server.
set -uo pipefail
SITE=${SITE:-https://7osni-dev.github.io/tajmi3/}
SERVER=${SERVER:-https://hosni-server-h-cloud.tailac190.ts.net}
FILE=${FILE:-https://github.com/7osni-dev/tajmi3/releases/latest/download/tajmi3-web.json}
TRIES=${TRIES:-4} WAIT=${WAIT:-90}  # a restart or a short cut of the internet at home is not worth an email

get() { curl -fsSL -m 20 "$1" 2>/dev/null; }
# grep reads to the end: with -q it stops at the first match, curl then fails and the site looks broken
site_ok() { get "$SITE" | grep 'tajmi3' >/dev/null; }
file_ok() { get "$FILE" | jq -e '.v > 0' >/dev/null 2>&1; }
server_ok() { get "$SERVER/health" | jq -e '.ok == true' >/dev/null 2>&1; }
backup_ok() { ! get "$SERVER/health" | jq -e '.backup == false' >/dev/null 2>&1; }  # older servers do not say
disk_ok() { ! get "$SERVER/health" | jq -e '.disk == false' >/dev/null 2>&1; }
errors_ok() { ! get "$SERVER/health" | jq -e '.errors == false' >/dev/null 2>&1; }
speed_ok() { ! get "$SERVER/health" | jq -e '.speed == false' >/dev/null 2>&1; }

declare -A SAY=(
  [server]="الخادم لا يستجيب: المزامنة وtajmi3 AI والتحديات مع الأصحاب متوقفة. تأكد أن الجهاز يعمل ومتصل بالإنترنت."
  [backup]="لم تُحفظ نسخة احتياطية سليمة من بيانات الخادم منذ أكثر من 36 ساعة."
  [disk]="قرص الخادم شبه ممتلئ: لا تُقبل حسابات جديدة ولا نسخ كبيرة حتى تُفرّغ مساحة."
  [errors]="تكررت أخطاء داخل الخادم في الساعات الأخيرة. نوع الخطأ يظهر في لوحة المطور ← الخادم."
  [speed]="الخادم بطيء: تأخر الرد على عدد من الطلبات في الساعات الأخيرة."
  [site]="الموقع لا يفتح."
  [file]="ملف التحديث غير متاح: لن تصل التحديثات الجديدة إلى التطبيق."
)
bad=(server backup disk errors speed site file)
for ((i = 1; i <= TRIES; i++)); do
  left=()
  for k in "${bad[@]}"; do "${k}_ok" || left+=("$k"); done
  bad=("${left[@]}")
  ((${#bad[@]} == 0 || i == TRIES)) && break
  sleep "$WAIT"
done

TITLE="تنبيه: شيء متوقف في tajmi3"
open=$(gh api "repos/$GITHUB_REPOSITORY/issues?state=open&creator=github-actions%5Bbot%5D&per_page=100" \
  --jq "[.[] | select(.title == \"$TITLE\")][0] | select(. != null) | [.number, (.body | capture(\"<!-- (?<k>.*) -->\").k)] | @tsv") || exit 1
num=${open%%$'\t'*} was=${open#*$'\t'}

if ((${#bad[@]} == 0)); then
  echo "all good"
  [ -z "$num" ] && exit 0
  gh api "repos/$GITHUB_REPOSITORY/issues/$num/comments" -f body="عاد كل شيء للعمل." >/dev/null &&
    gh api -X PATCH "repos/$GITHUB_REPOSITORY/issues/$num" -f state=closed >/dev/null
  exit
fi

echo "broken: ${bad[*]}"
body="<!-- ${bad[*]} -->"$'\n'
for k in "${bad[@]}"; do body+="- ${SAY[$k]}"$'\n'; done
body+=$'\n'"يُعاد الفحص تلقائياً، ويُغلق هذا التنبيه وحده عندما يعود كل شيء للعمل."
if [ -z "$num" ]; then
  gh api "repos/$GITHUB_REPOSITORY/issues" -f title="$TITLE" -f body="$body" -f "assignees[]=${GITHUB_REPOSITORY%%/*}" >/dev/null
elif [ "$was" != "${bad[*]}" ]; then  # something else broke, or part of it was fixed
  gh api -X PATCH "repos/$GITHUB_REPOSITORY/issues/$num" -f body="$body" >/dev/null &&
    gh api "repos/$GITHUB_REPOSITORY/issues/$num/comments" -f body="${body#*$'\n'}" >/dev/null
fi
