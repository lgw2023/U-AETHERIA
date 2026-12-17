from pathlib import Path
import json,re
w=Path(__file__).resolve().parent
source=w.parent/'QIGUANG-H10-READ-R07'
html=(source/'H系列进度.html').read_text().replace('R07','R08').replace('R06','R07')
html=html.replace('R07　寻行','R07　基线').replace('R08　续读','R08　回归')
html=html.replace('从刚才那一行接着读','读到页末，手指如何翻页？')
html=re.sub('<p>她的目光顺着书页走.*?</p>','''<p>人物沿用 R07 的读书与回应动作。新试验把手、书封和视线放进同一个坐标系。夹页手、纸背与内袖尚待补绘，影片中的栖光仍双手持书。</p>
<div class="links"><a href="翻页与接读.html">翻页与接读 · 交互试验 ↗</a><a href="review/turn.mp4">观看几何示范</a><a href="栖光相伴.command">实时启动</a></div>''',html)
html=html.replace('>翻页试验<','>旧版单页剖面<')
html=html.replace('id="zoom">放大眼睛</button>','id="zoom">放大眼睛</button><button id="bookZoom">放大手书</button>')
html=html.replace('</style>','''#window.book{border-radius:5px}
#window.book video{width:390%;margin-top:-124%;margin-left:-67%}
</style>''')
html=re.sub(r"(?m)^\$\('#zoom'\).onclick=.*$", """for(const [id,cls,alt] of [['zoom','zoom','放大眼睛'],['bookZoom','book','放大手书']]){
 $('#'+id).onclick=()=>{
  const state=!win.classList.contains(cls)
  win.classList.remove('zoom','book')
  $('#zoom').textContent='放大眼睛';$('#bookZoom').textContent='放大手书'
  if(state){win.classList.add(cls);$('#'+id).textContent='恢复全景'}
 }
}""",html)
stats=json.loads((w/'logs/summary.json').read_text())['tests']['study-1800']
summary=('P02 连续运行 {elapsed:.3f} 秒，平均 {fps:.3f} FPS，P95 {p95:.1f} ms，P99 {p99:.1f} ms。'
         '{over25} 次间隔超过 25 ms，最长 {peak:.1f} ms。此组只测正式阅读入口。').format(**stats)
html=re.sub('<p>P02 连续运行.*?</p>',f'<p>{summary}</p>',html)
html=re.sub('(?m)^.*<h3>从启动到首帧</h3>.*$', '''<div class="entry"><span class="index">H10 · R08</span><h3>翻过书脊</h3><div><p>试验从第九行末尾开始，卸力、抬腕、夹页、过脊、落页和归位依次发生。试着在越脊时连续叫两声，比较停住与完成交接两种处理。</p><a href="翻页与接读.html">交互诊断</a><a href="review/turn.mp4">原速几何片</a><a href="logs/trial.json">解算数据</a><a href="验收.md">实测与异常</a><a href="../QIGUANG-H10-READ-R07/负载对照.html">R07 历史曲线</a><a href="README.md">技术说明</a></div></div>''',html)
(w/'H系列进度.html').write_text(html)
