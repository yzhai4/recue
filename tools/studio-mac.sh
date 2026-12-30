#!/bin/bash
set -eu
umask 077
root=$(cd "$(dirname "$0")/.." && pwd)
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
dir="$HOME/.local/share/recue"
label="local.recue.studio"
url=http://127.0.0.1:28520
mkdir -p "$dir"
case "${1:-start}" in
 serve)
   cd "$root"
   exec "${2:-python3}" -u -m recue.studio --home "$dir" --port 28520
   ;;
 start|background)
   if ! launchctl list "$label" >/dev/null 2>&1; then
     if lsof -nP -iTCP:28520 -sTCP:LISTEN >/dev/null; then echo "28520 端口已占用";exit 1;fi
     py=$(command -v python3.11 || command -v python3)
     launchctl submit -l "$label" -o "$dir/studio.log" -e "$dir/studio.err" -- /bin/bash "$root/tools/studio-mac.sh" serve "$py"
   fi
   for i in {1..70};do
     if curl -fsS --max-time 1 "$url/health" 2>/dev/null |grep -q ReCue;then
       echo "$url/"
       if [ "${1:-start}" = start ];then open "$url/";fi
       exit 0
     fi
     sleep .15
   done
   echo "未能启动，请检查 $dir/studio.err";exit 1
   ;;
 stop)
   if launchctl list "$label" >/dev/null 2>&1;then launchctl remove "$label";fi
   for i in {1..100};do
     if ! launchctl list "$label" >/dev/null 2>&1;then break;fi
     sleep .1
   done
   echo "已关闭 ReCue，历史与规则仍保留。"
   ;;
 *) exit 2 ;;
esac
