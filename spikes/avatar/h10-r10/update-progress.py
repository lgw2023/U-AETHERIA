from pathlib import Path
import re,json
w=Path(__file__).resolve().parent
t=json.loads((w/'logs/tempo.json').read_text())
motion=json.loads((w/'logs/flight.json').read_text())
t.update(edge=motion['edge'],spine=motion['spine'])
for name,data in json.loads((w/'logs/tempo.raw.json').read_text()).items():
 t[name]['rate']=[round(x,5) for x in data['rate']]
(w/'tempo-data.js').write_text('window.cadence='+json.dumps(t)+'\n')
html=(w.parent/'QIGUANG-H10-READ-R09/H系列进度.html').read_text().replace('R09','R10').replace('R08　基线','R09　基线')
html=re.sub('翻一页，从 .*? 秒到 .*? 秒',f"翻一页，从 9.70 秒到 {t['candidate']['duration']:.2f} 秒",html)
html=re.sub('<p>从补绘量出.*?</p>','<p>纸角离手的时候，还在书脊右边。几何试验让手指更早松开，另用重力和弯曲能量检验纸会落到哪一边。正式阅读保留双手持书。</p>',html)
html=html.replace('夹页配准.html">查看补绘','松指与回落.html">松指与回落').replace('松手后的纸会继续落下。','定时轨迹让纸落到左页。自由回落另行试算。')
stats=json.loads((w/'logs/summary.json').read_text())['tests']['study-1800']
summary=('P02 连续运行 {elapsed:.3f} 秒，平均 {fps:.3f} FPS，P95 {p95:.1f} ms，P99 {p99:.1f} ms。'
         '{over25} 次间隔超过 25 ms，最长 {peak:.1f} ms。此组只测正式阅读入口。').format(**stats)
html=re.sub('<p>P02 连续运行.*?</p>',f'<p>{summary}</p>',html)
(w/'H系列进度.html').write_text(html)
