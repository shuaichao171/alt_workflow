#!/bin/sh
# 用法：sh sheet.sh <静帧目录> <输出图>  把目录里的 PNG 按名字顺序拼成 3x3
set -eu
# 从 PowerShell 直接调用 Git 的 sh.exe 时，PATH 可能不包含其自带的基础工具。
PATH=${PATH:+$PATH:}/usr/bin:/bin
export PATH
if [ "$#" -ne 2 ] || [ -z "$1" ] || [ -z "$2" ]; then
    echo '用法：sh sheet.sh <静帧目录> <输出图>' >&2
    exit 2
fi
d=$(CDPATH= cd -P -- "$1" && pwd -P)
out=$2

# 只清理本次复制的序号文件。目录被替换或混入其它文件时保留残留并报告。
dir_id() {
    stat -c '%d:%i' "$1" 2>/dev/null || stat -f '%d:%i' "$1"
}
cleanup_frames() {
    [ -n "$owner" ] && [ ! -L "$tmp" ] && [ "$(dir_id "$tmp")" = "$owner" ] || return 1
    while [ "$i" -gt 0 ]; do
        frame=$(printf '%s/%02d.png' "$tmp" "$i")
        if [ -f "$frame" ] && [ ! -L "$frame" ]; then
            rm -- "$frame" || return 1
        fi
        i=$((i-1))
    done
    rmdir -- "$tmp" && [ ! -e "$tmp" ] && [ ! -L "$tmp" ]
}
cleanup() {
    status=$?
    trap - EXIT HUP INT TERM
    if ! cleanup_frames; then
        echo "临时目录未完全清理，请检查路径、占用及权限：$tmp" >&2
        if [ "$status" -eq 0 ]; then status=1; fi
    fi
    exit "$status"
}

i=0
owner=
tmp=$(mktemp -d "$d/.sheet.XXXXXXXXXX")
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
owner=$(dir_id "$tmp")
for f in "$d"/*.png; do
    [ -f "$f" ] || continue
    i=$((i+1))
    cp "$f" "$(printf '%s/%02d.png' "$tmp" "$i")"
done
if [ "$i" -eq 0 ]; then
    echo "没有 PNG 静帧：$d" >&2
    exit 2
fi
ffmpeg -v error -y -i "$tmp/%02d.png" -vf "scale=640:-1,tile=3x3:padding=6:color=white" -frames:v 1 "$out"
