from pathlib import Path
import re,json
w=Path(__file__).resolve().parent
t=json.loads((w/'logs/tempo.json').read_text())
motion=json.loads((w/'logs/flight.json').read_text())
t.update(edge=motion['edge'],spine=motion['spine'],foot=motion['foot'])
for name,data in json.loads((w/'logs/tempo.raw.json').read_text()).items():
 t[name]['rate']=[round(x,5) for x in data['rate']]
(w/'tempo-data.js').write_text('window.cadence='+json.dumps(t)+'\n')
html=(w.parent/'QIGUANG-H10-READ-R11/H系列进度.html').read_text().replace('R11','R12').replace('R10','R11')
html=html.replace('翻一页，从 8.73 秒到 8.52 秒','栖光自己翻过一页')
html=html.replace('食指托住上缘，等两个纸角都过了书脊再松手。试验保留原速，正式角色仍双手持书。','她把书朝左手挪了挪，右手从书封移到纸角。等纸页越过书脊，她松开手指，扶稳书，接着读。')
html=html.replace('"review/pair.mp4','"review/spread.mp4').replace('1379','599').replace('/ 23 s','/ 10 s').replace('R12　回归','R12　翻页')
html=re.sub('<div class="links">.*?</div>','<div class="links"><a href="review/portrait.mp4">原速翻页 ↗</a><a href="翻页实拍.html">手书放大与透明帧</a><a href="review/knock.mp4">翻页中呼唤两次</a><a href="栖光相伴.command">实时启动</a></div>',html,count=1)
labels=[('0.00','第九行末尾'),('0.90','松开书封'),('2.383333','捻起纸角'),('3.40','食指托送'),('4.833333','纸角投影过脊'),('5.25','松指'),('5.90','回腕'),('7.533333','重新扶住书封'),('8.266667','书页落稳'),('9.40','接着读')]
chapters=''.join(f'<li><button data-time="{t}"><time>{float(t):05.2f}</time>{name}</button></li>' for t,name in labels)
html=re.sub('<ul class="chapters">.*?</ul>',f'<ul class="chapters">{chapters}</ul>',html,flags=re.S)
html=html.replace('封后只保留可见掌缘，翻页仍是独立的几何试验。','这一段保留原来的阅读轨迹，另可对比翻页动作。').replace('href="review/reading.mp4">阅读示范','href="review/pair.mp4">旧轨迹回归')
html=html.replace('<h3>翻过书脊</h3>','<h3>书页几何</h3>').replace('<a href="翻页与接读.html">交互诊断','<a href="节奏对照.html">R10 与 R11 节奏</a><a href="review/gaze.mp4">视线对照</a><a href="翻页与接读.html">交互诊断')
html=html.replace('分别查看两段带 Alpha 的 ProRes 或 PNG 序列。','查看正式翻页、开书和抱书的透明序列。').replace('<a href="review/qiguang-4444.mov">','<a href="review/turn-4444.mov">翻页影片</a><a href="review/qiguang-4444.mov">')
stats=json.loads((w/'logs/summary.json').read_text())['tests']['study-1800']
summary=('P02 连续运行 {elapsed:.3f} 秒，平均 {fps:.3f} FPS，P95 {p95:.1f} ms，P99 {p99:.1f} ms。'
         '{over25} 次间隔超过 25 ms，最长 {peak:.1f} ms。正式阅读入口自动翻页。').format(**stats)
html=re.sub('<p>P02 连续运行.*?</p>',f'<p>{summary}</p>',html)
(w/'H系列进度.html').write_text(html)
