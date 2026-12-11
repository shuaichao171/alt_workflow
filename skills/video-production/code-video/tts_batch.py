"""一次加载 Qwen3-TTS，逐句生成旁白 WAV，并记录每句时长。

用法（用 QWEN3_TTS_DIR 下 runtime 的 python 运行）：
    python tts_batch.py <QWEN3_TTS_DIR>/model script.json audio [说话人] [语气描述]
script.json：[{"id": "s01", "text": "字幕文字", "say": "可选：给配音读的写法"}]
"""
import json, os, sys
from pathlib import Path
os.environ["HF_HUB_OFFLINE"] = "1"; os.environ["TRANSFORMERS_OFFLINE"] = "1"
import soundfile as sf, torch
from qwen_tts import Qwen3TTSModel

model_dir, script, out_dir = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
speaker = sys.argv[4] if len(sys.argv) > 4 else "Uncle_Fu"
style = sys.argv[5] if len(sys.argv) > 5 else "沉稳庄重的历史纪录片旁白，语速稍慢，句间自然停顿"
model = Qwen3TTSModel.from_pretrained(str(model_dir), device_map="cuda:0", local_files_only=True,
    dtype=torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16, attn_implementation="sdpa")
lines = json.loads(script.read_text(encoding="utf-8"))
out_dir.mkdir(parents=True, exist_ok=True)
meta = []
for ln in lines:
    with torch.inference_mode():
        waves, sr = model.generate_custom_voice(text=ln.get("say", ln["text"]), language="Chinese", speaker=speaker, instruct=style)
    p = out_dir / f"{ln['id']}.wav"
    sf.write(p, waves[0], sr, format="WAV", subtype="PCM_16")
    meta.append({"id": ln["id"], "dur": len(waves[0]) / sr})
    print(ln["id"], f"{meta[-1]['dur']:.2f}s", flush=True)
(out_dir / "durations.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
