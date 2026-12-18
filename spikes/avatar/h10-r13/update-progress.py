from pathlib import Path
import re,json
w=Path(__file__).resolve().parent
t=json.loads((w/'logs/tempo.json').read_text())
motion=json.loads((w/'logs/flight.json').read_text())
t.update(edge=motion['edge'],spine=motion['spine'],foot=motion['foot'])
for name,data in json.loads((w/'logs/tempo.raw.json').read_text()).items():
 t[name]['rate']=[round(x,5) for x in data['rate']]
(w/'tempo-data.js').write_text('window.cadence='+json.dumps(t)+'\n')
html=(w.parent/'QIGUANG-H10-READ-R12/H系列进度.html').read_text().replace('R12','R13').replace('R11','R12')
html=html.replace('栖光自己翻过一页','合上书，听你说话').replace('R13　翻页','R13　连续合书').replace('R12　基线','R12　直接抱书')
html=html.replace('她把书朝左手挪了挪，右手从书封移到纸角。等纸页越过书脊，她松开手指，扶稳书，接着读。','最后一行读完，她收起书页，左手扶住书脊，右手转到书底。等书抱稳，她已经抬眼看向你。')
html=html.replace('"review/spread.mp4','"review/finish-pair.mp4')
html=re.sub('<div class="links">.*?</div>','<div class="links"><a href="review/finish.mp4">原速合书 ↗</a><a href="合书倾听.html">逐帧放大</a><a href="栖光相伴.command">实时启动</a><a href="review/portrait.mp4">8.30 秒翻页</a><a href="翻页实拍.html">握持对照</a><a href="review/knock.mp4">呼唤与接读</a></div>',html,count=1)
html=html.replace('review/qiguang-4444.mov">合书影片','review/qiguang-4444.mov">抱书影片').replace('同轨对照','同起点对照')
labels=[('0.00','最后一行'),('1.00','到达页末'),('1.50','开始合书'),('3.40','封面绕书脊转动'),('3.95','左臂换位'),('4.70','目光转向你'),('5.20','右手托住书底'),('5.90','双手靠拢'),('6.50','抱稳'),('7.533333','侧耳倾听'),('9.40','自然呼吸')]
chapters=''.join(f'<li><button data-time="{t}"><time>{float(t):05.2f}</time>{name}</button></li>' for t,name in labels)
html=re.sub('<ul class="chapters">.*?</ul>',f'<ul class="chapters">{chapters}</ul>',html,flags=re.S)
html=html.replace('R10 与 R12 节奏','R12 与 R13 节奏').replace('查看正式翻页、开书和抱书的透明序列。','查看合书、翻页、开书和抱书的透明序列。').replace('<a href="review/turn-4444.mov">','<a href="review/close-4444.mov">合书影片</a><a href="review/turn-4444.mov">')
html=html.replace('<h3>书页几何</h3>', '''<h3>阅读结束</h3><div><p>现在可以随时合书，也能等到这页读完。中途叫她会先抬眼，翻到一半时先把纸收稳。</p><a href="review/finish-pair.mp4">合书对照</a><a href="review/spread.mp4">翻页对照</a><a href="logs/close-rig.json">关节轨迹</a><a href="边界与复核.md">验收边界</a></div></div>
<div class="entry"><span class="index">H10 · R13</span><h3>书页几何</h3>''')
stats=json.loads((w/'logs/summary.json').read_text())['tests']['study-1800']
summary=('P02 连续运行 {elapsed:.3f} 秒，平均 {fps:.3f} FPS，P95 {p95:.1f} ms，P99 {p99:.1f} ms。'
         '{over25} 次间隔超过 25 ms，最长 {peak:.1f} ms。正式阅读入口自动翻页。').format(**stats)
html=re.sub('<p>P02 连续运行.*?</p>',f'<p>{summary}</p>',html)
(w/'H系列进度.html').write_text(html)
