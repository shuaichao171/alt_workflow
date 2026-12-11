#!/bin/sh
# 分段渲染：sh render_chunks.sh <page.html> <总时长> <段数> <输出.mp4>；每段失败最多重试 3 次，最后无损拼接
page=$1; total=$2; parts=$3; out=$4
mkdir -p out/chunks; : > out/chunks/list.txt
i=0
while [ $i -lt $parts ]; do
  a=$(node -e "console.log((Math.round($total*30/$parts*$i)/30).toFixed(4))"); b=$(node -e "console.log((Math.round($total*30/$parts*($i+1))/30).toFixed(4))")
  f=out/chunks/c$i.mp4; try=0
  until [ -s $f.ok ]; do
    try=$((try+1)); [ $try -gt 3 ] && { echo "段 $i 失败"; exit 1; }
    node render.mjs video $page $f $a $b 30 4 > out/chunks/c$i.log 2>&1 && touch $f.ok && echo ok > $f.ok
    echo "段 $i ($a-$b) 第 $try 次：$(tail -1 out/chunks/c$i.log)"
  done
  echo "file 'c$i.mp4'" >> out/chunks/list.txt; i=$((i+1))
done
ffmpeg -v error -y -f concat -safe 0 -i out/chunks/list.txt -c copy $out && echo "拼接完成 → $out"
