from catalog import *
from pathlib import Path
data=load(W/'logs/summary.json')
timing=load(W/'logs/tempo.json')
trial=load(W/'logs/trial.json')
a,b,c=[timing[k] for k in ['baseline','uniform','candidate']]
t=trial['flow']['times']
m=trial['metrics'];v=trial['maxima'];s=data['tests']['study-1800']
maxstep=max(x for k,x in v.items() if k.startswith(('xy-','depth-')))
rows=trial['runs']
comparison=[r for r in rows if r['seed']==93 and r['at']==t['sweep']]
assert len(comparison)==2
rig=load(W/'logs/rig-motion.json')
import re
tries,withdrawals=map(int,re.findall(r'\d+',(W/'logs/recovery.log').read_text()))
audio=[load(W/f'logs/{k}.json')['maxSkew']*1000 for k in ('exchange-36','chapter-27')]
brake=load(W/'logs/brake.json')
flight=load(W/'logs/flight.json')
sweeps=load(W/'logs/swept.json')
skin=load(W/'logs/skin.json')
pixels=load(W/'logs/page-pixels.json')
live=load(W/'logs/portrait-track.json')
called=load(W/'logs/knock-track.json')
close=load(W/'logs/close-rig.json')
motion=load(W/'logs/continuity.json')
apple=load(W/'logs/close-clients.json')
def limits(name):
 return ' 至 '.join(f'{f(r["area"][name][i] for r in close):.5f}' for i,f in enumerate((min,max)))
out=f"""# 栖光 H10 R13 验收记录

[原速合书](review/finish.mp4) · [合书对照](review/finish-pair.mp4) · [逐帧检查](合书倾听.html) · [透明合书](review/close-4444.mov) · [实时启动](栖光相伴.command)

## 阅读收尾

正式角色可立即合书或在本页最后一行读完时合书。对照从第九行末尾前 1 秒开始，零起算到第 60 帧开始收尾，第 390 帧完成交接。R12 在同一时刻直接切换到 P03。R13 由原阅读控制器推动书脊、双手、前臂和注视，5.50 秒共 330 个帧间隔。两侧前 60 帧控制向量相同。合书的 5 张全尺寸透明关键帧与成片渲染读回逐像素一致。

[六条姿态轨迹](logs/close-rig.json)中，二维网格面积比 {limits('flat')}，绕书脊转动的后封按三维材料面积计算为 {limits('board')}，投影方向始终为正。翻转的封面在透视下会变窄，单独记录三维材料面积，不能用投影面积代表纸张拉伸。单帧单轴最大步长 {max(max(r['steps'].values()) for r in close):.5f} 工作像素。指标针对每张网格的顶点，不能代表切换纹理时两个不同轮廓的光流。

[状态检查](logs/close-clock.log)覆盖第一和第二页结束、8 个请求时间、早撤与晚落、连续呼唤、重新启动阅读与退出。[实时入口记录](logs/close-active.json)包含暂停和销毁。[逐帧明暗变化](logs/continuity.json)取 600 × 800 播放画面的手书区域，帧间平均绝对灰度差的峰值从 R12 直接切换的 {motion['close']['snap']['summary']['peak']:.2f} 降到 {motion['close']['finish']['summary']['peak']:.2f}。这个值只描述画面突变，不代表手指解剖或美术质量。合书透明往返最大误差为 {load(W/'logs/close-transparent.json')['maxAlphaError']} 级。

### 翻页与接读

[原速翻页](review/portrait.mp4) · [R12 与 R13](review/spread.mp4) · [呼唤两次](review/knock.mp4) · [逐帧放大](翻页实拍.html) · [透明影片](review/turn-4444.mov)

## 正式角色

P02 持续阅读每九行进入翻页。独占实测自动落页 {data['reading']['landed']} 次。原速对照从种子 93 的第 {live['tick']} 个 120 Hz 时刻开始，两侧各保留 600 帧。左边为 R12 翻页，右边为 R13。右侧第 490 帧书签推进一次，第 498 帧接读，以零为首帧。另片在 3.00 和 4.80 秒呼唤，最后落页 {called['count']} 次，回到阅读。

[26 条手袖轨迹](logs/skin.json)检验 P02 握持网格、托页手、腕袖与封面。二维正面积比 {min(r['min'] for r in skin['rows']):.5f} 至 {max(r['max'] for r in skin['rows']):.5f}。所有额外网格与纸面投影最大单轴步长 {max(skin['speed'].values()):.5f} 工作像素。指尖控制点最大偏差 {max(r['grip'] for r in skin['rows']):.5f}，腕袖两点间距最大逐帧变化 {max(r['wrist'] for r in skin['rows']):.5f}。腕和袖口共用同一张连续网格。手指控制点精度不代表皮肤轮廓精度。书移向支撑侧的最大行程为 125 工作像素。

[逐帧像素](logs/page-pixels.json)记录 600 帧透明图。手书区域最小右侧留白 {pixels['clearance']['right']} 像素。五个全尺寸采样与第二次正式输出逐像素相同。透明 ProRes 往返 Alpha 峰差 {load(W/'logs/turn-transparent.json')['maxAlphaError']}。另见[交互日志](logs/page-active.json)、[分层来源](logs/parts.json)与[实际边界](边界与复核.md)。

### 几何诊断

[视线与书页](review/gaze.mp4) · [回望接读](review/answer.mp4) · [书内视角](review/atlas.mp4) · [重复呼唤](review/turn.mp4) · [翻页试验](翻页与接读.html) · [同起点对照](review/tempo.mp4) · [夹页配准](夹页配准.html) · [进度](H系列进度.html) · [实时阅读](栖光相伴.command) · [回到 R12](回退H10-R12.command)

## 时间分配

按第九行末次注视交接到双手分担完毕并允许接读计算。两版使用 P02 数据、相同的种子和 120 Hz 控制器。速度以每秒 60 帧验收，工作视口 1200 × 1600。没有切除最初帧、削减网格或加速影片。下表复核 R12 与 R13 的时间映射。起手提前 6 帧完成，落页后归位再提前 7 帧。

|阶段起点|R12 秒|R13 秒|
|---|---:|---:|
"""
labels='视线先行 卸力 离封 夹页 起纸 送向书脊 松指 回腕 绕回封角 落页 重新承重 允许接读'.split()
for name,k in zip(labels,['lead','support','reach','pinch','lift','sweep','release','return','dock','land','settle','read']):
 x,y=timing['stages'][k]
 if k=='read':x=a['duration']
 out+=f'|{name}|{x:.3f}|{y:.3f}|\n'
out+=f"""
R12 为 {a['frames']} 帧间隔，R13 为 {c['frames']} 帧间隔，缩短 {timing['reduction']:.1%}。起纸至落页为 {t['land']-t['lift']:.3f} 秒。从视线先行计入，读书等待、呼唤和后续接读时间单列。R13 先让拇指让开，再由食指托送。上角投影在 {flight["edge"]:.3f} 秒越过书脊，书本坐标中上下两角分别在 {flight["spine"]:.3f} 和 {flight["foot"]:.3f} 秒过中面。{t["release"]:.3f} 秒开始松手。自由回落另见[动力学试算](松指与回落.html)。

在同一冻结书姿上，将 R12 等比压至 R13 时长，{b['above']} 个间隔越限，单轴峰值 {b['peak']:.4f}。按全部测点速度分配时间后，R13 在同一书姿峰值 {c['peak']:.4f}。该对照只用于分离动作速度影响。动态姿态、呼唤、回撤另行逐帧约束。单看纸角横移 {trial['flow']['cornerTravel']:.2f} 工作像素，60 FPS 下已需超过 {trial['flow']['xOnlySeconds']:.3f} 秒。该下界针对起点书姿固定时的整幅页片，不能当作自然翻页用时。

[速度对照](logs/tempo.json) · [逐帧曲线](logs/tempo.raw.json) · [控制器记录](logs/trial.json) · [读回像素](logs/lab-pixels.json)

## 扭转与制动

上下缘对应点扣除页高后的最大错位为 {m["maxTwist"]:.3f} 书本单位。指腹托送期间代理表面对纸面投影的偏差上限 {v["pushScreen"]:.3g} 工作像素。{len(sweeps)} 条轨道共 {sum(x["intervals"] for x in sweeps):,} 个帧间隔，通过胶囊体与纸面、书封的连续检查。

默认倾角下，以松手速度自由积分，纸在 {brake["rawSeconds"]:.3f} 秒后触页，固定书姿单轴峰值 {brake["rawPeak"]:.3f}。成片从松手后首个 120 Hz 采样到落页用 {brake["seconds"]:.3f} 秒，纸面峰值 {brake["brakedPeak"]:.3f}。末段翻页进度速率从 {brake["approach"]:.4f}/s 降到 {brake["final"]:.4f}/s。轨迹反算需耗散 {1e6*brake["work"]:.2f} µJ，另有 {1e6*brake["assist"]:.3f} µJ 正功。这里用定时曲线控制，尚未实测材料或被动力。

[制动预算](logs/brake.json) · [六种松手条件](logs/handoff.json) · [托送不足与重试](logs/shortfall.json)

## 夹页与交互

[检查原件与差异](intake/review.json) · [可见分区](intake/visible.json) · [素材边界](补绘与动作依赖.md)

配准图人工选点用于约束代理姿势。纸角在 {timing['contactTime']:.3f} 秒到达选点。原画平面拟合误差仅反映对所选坐标的求解精度。未验证遮挡下的手指体积、衣袖延伸和实际受力。几何拟合不能代替原画质量验收。

共 {len(rows)} 条正常与呼唤轨道、{len(trial['cancel'])} 条撤销轨道，{m['frames']} 个 60 Hz 采样，完整夹持 {m['grips']} 个。三维纸页面积比 {m['minRatio']:.6f} 至 {m['maxRatio']:.6f}，单轴峰值 {maxstep:.5f}，指尖偏差 {v['anchor']:.7f}，腕袖变化 {v['wristGap']:.5f} 工作像素。指腹至纸面投影误差 {v['pinchScreen']:.3g}。中面与书封共检查 {trial['collisions']['segments']} 条代理中心线，穿过书封 {trial['collisions']['cover']}，穿过纸面 {trial['collisions']['page']}。另做[指节和指腹连续扫掠](logs/swept.json)，详见[范围与限制](边界与复核.md)。纸面侧向对准镜头时允许投影变号。正反面按三维面积单独检查。

夹住纸角开始送页时首次呼唤，1.8 秒后再呼唤。停住方案在 {comparison[0]['doneAt']:.3f} 秒归位，起纸后完成交接方案在 {comparison[1]['doneAt']:.3f} 秒归位。均只提交一页。归位与结束倾听分别计时。互动时是否保持由上层选择。能在开始松指前刹停就撤回，分离后落页一次，撤回后仅由明确重试启动。姿态切换和退出销毁令牌。

[承载动作的 23 层网格](logs/rig-motion.json)另外检查六条轨迹，每帧 11,486 个三角形，面积均为正，面积比 {min(x["min"] for x in rig):.5f} 至 {max(x["max"] for x in rig):.5f}，单轴上限实测 {max(x["step"] for x in rig):.5f} 像素。基础手书绑定和几何夹页手分别核对。[边界试验](logs/leaf-clock.log)覆盖 120 个时点和 9 个撤销案例，[逐时点撤销](logs/recovery.log)覆盖两种策略下 {tries:,} 个仍有效的请求，{withdrawals:,} 次撤回。松指之后被叫住时不再将纸停在空中。

## 正式入口

[总表](logs/summary.json) · [时序](logs/checks.txt) · [独占原始采样](logs/study-1800.raw.json) · [资源](logs/study-1800.resources.json) · [逐分钟](logs/long-summary.json) · [客户端](logs/clients.json) · [清理](logs/cleanup.json)

本机 {data['system']}，运行锁 {data['runtime']}。P02 在 {s['start']} 至 {s['end']} 独占实测，按单调时钟计时。保留启动数据。CPU 均值 {s['cpu']:.2f}%，RSS 中位 {data['memory']['study-1800']['medianMiB']:.2f} MiB。{data['reading']['calls']} 次呼唤，{data['reading']['returns']} 次回书。其余短测、导出、模拟器分时进行，只有并行组叠加影片负载。

|测试|秒|帧|FPS|P95 ms|P99 ms|峰值 ms|GL 错误|通过|
|---|---:|---:|---:|---:|---:|---:|---:|---|
"""
for k,q in data['tests'].items():
 out+=f"|{k}|{q['elapsed']:.3f}|{q['frames']}|{q['fps']:.3f}|{q['p95']:.2f}|{q['p99']:.2f}|{q['peak']:.2f}|{q['errors']}|{q['passed']}|\n"
out+=f"""
[角色网格](logs/mesh-parity.json) · [手书测量](logs/binding.log) · [像素回归](logs/parity.json) · [有声互动](review/chapter.mp4) · [透明检查](透明检查.html)

[R12 基线](logs/baseline.json)覆盖四份清单共 5,006 条。与 R12 的 357,833,536 个身体网格坐标相同，六条示范轨迹相同，252 帧抱书留出画面匹配，834 项透明样本比对通过。中文交互与接读实测音画最大时差分别为 {audio[0]:.3f} 和 {audio[1]:.3f} ms。

macOS 与 iPhone 17 模拟器 iOS 26.5 使用正式翻页 600 帧、合书 600 帧及抱书 180 帧离屏回放。[逐轮测量](logs/native-metrics.json)与[未通过项](边界与复核.md)另列。每端三组各三轮，逐帧 RGBA 及暂停、取消、跳转、资源释放由日志单独核对。未测实体 iPhone。未安装、合并或发行。

|平台|档位|提交帧数|每轮缺帧|
|---|---|---|---|
"""
for platform,items in data['apple'].items():
 for key,q in items.items():out+=f"|{platform}|{key}|{q['presented']}|{q['misses']}|\n"
for platform,rows in apple.items():
 log=(W/f'logs/close-{platform}.log').read_text()
 counts=[(int(a),int(b)) for a,b in re.findall(r'demands 600 presented (\d+).*?pending at tick (\d+)',log)]
 assert len(counts)==len(rows)==3 and all(n==row['frames']==600 and missed==0 for (n,missed),row in zip(counts,rows))
 out+=f"|{platform}|close-alpha|{[n for n,_ in counts]}|{[m for _,m in counts]}|\n"
out+='\n[合书三轮提交间隔](logs/close-clients.json)\n'
out+='\n## 原速回放\n\n|片名|帧|播放器报告丢帧|倍速|\n|---|---:|---:|---:|\n'
for f in sorted((W/'logs').glob('*playback.json')):
 q=load(f)
 out+=f"|{f.stem}|{q['total']}|{q['dropped']}|{q['rate']}|\n"
out+='\n[失败与未验证项](边界与复核.md) · [源码清单](source.sha256) · [交付清单](delivery.sha256)\n'
(W/'验收.md').write_text(out)
