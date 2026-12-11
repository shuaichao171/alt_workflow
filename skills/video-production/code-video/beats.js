// 画面与配乐共用的节拍表（浏览器 <script> 与 Node require 都能加载）。
// s = 旁白段序号；kw = 该段里触发节拍的字幕关键词（空则取段落起点）；e = 配乐能量 0～1；big = 重拍（上升音效 + 冲击音 + 画面爆光）。
// 其余字段（title、note 等）由画面页自由使用。
const BEATDEF = [
  { s: 0, kw: '', title: '示例', note: '代码驱动的视频', e: 0.4 },
  { s: 1, kw: '', title: '时间轴', note: '旁白即时钟', e: 0.6 },
  { s: 1, kw: '字幕节拍', title: '节拍', note: '画面与配乐同步', e: 0.8, big: 1 },
  { s: 2, kw: '', title: '读法', note: '字幕与配音分开写', e: 0.5 },
];
function beatTimes(TL) {
  const CL = TL.clips;
  // 段与段之间的切点取两段旁白空隙的中点
  const CUT = CL.map((c, i) => i === 0 ? 0 : (CL[i - 1].start + CL[i - 1].dur + c.start) / 2);
  const out = BEATDEF.map(b => {
    let t0 = b.s === 0 ? 0.1 : CUT[b.s] + 0.05;
    if (b.kw) { const sub = CL[b.s].subs.find(x => x.text.includes(b.kw)); if (sub) t0 = sub.a - 0.1; }
    return { ...b, t0 };
  });
  out.forEach((b, i) => { b.t1 = i < out.length - 1 ? out[i + 1].t0 : TL.total + 1; });
  return out;
}
if (typeof module !== 'undefined') module.exports = { BEATDEF, beatTimes };
