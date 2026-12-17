from pathlib import Path
import re,json
w=Path(__file__).resolve().parent
t=json.loads((w/'logs/tempo.json').read_text())
motion=json.loads((w/'logs/flight.json').read_text())
t.update(edge=motion['edge'],spine=motion['spine'],foot=motion['foot'])
for name,data in json.loads((w/'logs/tempo.raw.json').read_text()).items():
 t[name]['rate']=[round(x,5) for x in data['rate']]
(w/'tempo-data.js').write_text('window.cadence='+json.dumps(t)+'\n')
html=(w.parent/'QIGUANG-H10-READ-R10/H系列进度.html').read_text().replace('R10','R11').replace('R09','R10')
html=re.sub('翻一页，从 .*? 秒到 .*? 秒',f"翻一页，从 8.73 秒到 {t['candidate']['duration']:.2f} 秒",html)
html=re.sub('<p>纸角离手的时候.*?</p>','<p>食指托住上缘，等两个纸角都过了书脊再松手。试验保留原速，正式角色仍双手持书。</p>',html)
html=html.replace('<div class="links">','<div class="links"><a href="review/gaze.mp4">视线与翻页 ↗</a><a href="review/answer.mp4">两次呼唤</a>',1)
html=html.replace('<a href="节奏对照.html">原速翻页对照','<a href="review/atlas.mp4">星图翻页 ↗</a><a href="节奏对照.html">同帧对照').replace('定时轨迹让纸落到左页。自由回落另行试算。','切到书内视角可看纸背。试试托送不足，书签会留在原行。')
stats=json.loads((w/'logs/summary.json').read_text())['tests']['study-1800']
summary=('P02 连续运行 {elapsed:.3f} 秒，平均 {fps:.3f} FPS，P95 {p95:.1f} ms，P99 {p99:.1f} ms。'
         '{over25} 次间隔超过 25 ms，最长 {peak:.1f} ms。此组只测正式阅读入口。').format(**stats)
html=re.sub('<p>P02 连续运行.*?</p>',f'<p>{summary}</p>',html)
(w/'H系列进度.html').write_text(html)
