#!/bin/sh
# 混音：配乐铺底 + 卡点音效（音效出现时配乐轻微让位），整体响度归一到 -16 LUFS。
# 有 audio/voice.wav（配音模式）时再叠旁白，配乐按旁白侧链压低。
MV=${MUSIC_VOL:-0.6}
if [ -f audio/voice.wav ] && [ "$VOICE" = "1" ]; then
  ffmpeg -v error -y -i audio/voice.wav -i audio/music.wav -i audio/sfx.wav -filter_complex \
   "[0]aformat=channel_layouts=stereo,asplit=2[v][sc];[1]volume=0.35[m];[m][sc]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=450[md];[v][md][2]amix=inputs=3:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=11[a]" \
   -map "[a]" -ar 48000 audio/mix.wav
else
  ffmpeg -v error -y -i audio/music.wav -i audio/sfx.wav -filter_complex \
   "[1]asplit=2[s][sc];[0]volume=${MV}[m];[m][sc]sidechaincompress=threshold=0.05:ratio=3:attack=5:release=250[md];[md][s]amix=inputs=2:normalize=0,acompressor=threshold=0.08:ratio=4:attack=1:release=120:makeup=2,alimiter=limit=0.7:level=false,loudnorm=I=-16:TP=-1.5:LRA=11[a]" \
   -map "[a]" -ar 48000 audio/mix.wav
fi
