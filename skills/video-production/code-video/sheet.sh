#!/bin/sh
# 用法：sh sheet.sh <静帧目录> <输出图>  把目录里的 PNG 按名字顺序拼成 3x3
d="$1"; o="$2"; tmp="$d/_seq"; rm -rf "$tmp"; mkdir -p "$tmp"; i=0
for f in $(ls "$d"/*.png | sort); do i=$((i+1)); cp "$f" "$tmp/$(printf %02d $i).png"; done
ffmpeg -v error -y -i "$tmp/%02d.png" -vf "scale=640:-1,tile=3x3:padding=6:color=white" -frames:v 1 "$o"; rm -rf "$tmp"
