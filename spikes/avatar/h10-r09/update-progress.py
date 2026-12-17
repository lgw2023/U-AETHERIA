from pathlib import Path
import re,json
w=Path(__file__).resolve().parent
t=json.loads((w/'logs/tempo.json').read_text())
for name,data in json.loads((w/'logs/tempo.raw.json').read_text()).items():
 t[name]['rate']=[round(x,5) for x in data['rate']]
(w/'tempo-data.js').write_text('window.cadence='+json.dumps(t)+'\n')
html=(w.parent/'QIGUANG-H10-READ-R08/H系列进度.html').read_text().replace('R08','R09').replace('R07','R08')
html=html.replace('读到页末，手指如何翻页？',f"翻一页，从 16.83 秒到 {t['candidate']['duration']:.2f} 秒")
html=re.sub('<p>人物沿用.*?</p>','<p>从补绘量出指腹与纸角的位置，让回腕和落页同时进行。新动作可在独立试验里打断和恢复。左侧影片仍用原来的双手持书画面。</p>',html)
html=html.replace('<a href="翻页与接读.html">翻页与接读 · 交互试验 ↗</a>','<a href="节奏对照.html">原速翻页对照 ↗</a><a href="翻页与接读.html">交互试验</a><a href="夹页配准.html">查看补绘</a>')
html=html.replace('R06 与 R08','R06 与 R07').replace('R08 历史曲线','历史曲线').replace('R08/负载对照','R07/负载对照')
html=html.replace('试着在越脊时连续叫两声，比较停住与完成交接两种处理。','试着在夹住纸角时连续叫两声，比较停住与完成交接两种处理。松手后的纸会继续落下。')
stats=json.loads((w/'logs/summary.json').read_text())['tests']['study-1800']
summary=('P02 连续运行 {elapsed:.3f} 秒，平均 {fps:.3f} FPS，P95 {p95:.1f} ms，P99 {p99:.1f} ms。'
         '{over25} 次间隔超过 25 ms，最长 {peak:.1f} ms。此组只测正式阅读入口。').format(**stats)
html=re.sub('<p>P02 连续运行.*?</p>',f'<p>{summary}</p>',html)
(w/'H系列进度.html').write_text(html)
