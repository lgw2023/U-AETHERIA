from catalog import W,load
import re

def data(name):return load(W/'logs'/(name+'.json'))
r=data('summary')
s=r['tests']['study-1800']
g=data('trial')
a=g['maxima'];m=g['metrics']
lines=[]
write=lines.append
write(f'''# 栖光 · H10 R08 验收

[实时阅读](栖光相伴.command) · [进度与对照](H系列进度.html) · [翻页交互试验](翻页与接读.html) · [翻页几何片](review/turn.mp4) · [精确回退](回退H10-R07.command)

**独立技术试验。** 人物没有增加翻页画面。R08 保留 H08 R04 N 及 R07 读书、抱书与回应的形象和运动。P02 读到模拟页末的计时钩子只存在于诊断副本。未识别正文，P02 与 P03 仍直接切换。角色夹页原画尚未收到。未合并、安装或发行。

[基线核对](logs/baseline.json)覆盖 R07 源码 289、交付 2318、实时 29、原生 13，共 2649 项。R07 三条原片以 1 倍速复播，阅读、接读、并排分别报告 1、0、1 帧播放丢失。历史结论和失败留在 [R07 原工程](../QIGUANG-H10-READ-R07/验收.md)。启动和回退均在新目录设置临时文件，回退直接执行 R07 适配器。最终运行清单为 {r['runtime']}。

## 单页、两手和书签

[三维解算](folio.mjs) · [时序与取消](leaf-clock.mjs) · [真实阅读轨迹](logs/trial.json) · [像素遮挡](logs/lab-pixels.json) · [补绘准备](补绘与动作依赖.md)

以 H03 全图为起点，减去裁切原点 (200, 140)，按 P02 的 2.2 倍缩放与 (-119, 393) 平移绑定，再叠加 carrier 的封面折角、缩放、旋转与位移。腕、袖、指位置从变形后的三角形取重心插值。两内边中点连成装订线，两侧外封的上下角控制纸片投影。同一批点构造和检查参考系，角点重合不能证明透视真实。

64 段切线沿弧长积分，装订方向长度 121，厚度 0.42，单位为 H03 原画像素。角度沿页宽变化，页缘先行。两层纸面由法线偏移，外缘闭合，正面、背面、外封和指腹代理共同做深度测试。3D 面积比为 {m['minRatio']:.6f}–{m['maxRatio']:.6f}，投影有正负两种朝向。最大纸宽误差 {a['length']:.3g}，厚度误差 {a['thickness']:.3g}。侧对镜头时允许投影接近零。

共 {len(g['runs'])} 条解算轨道，{m['frames']} 帧，{m['grips']} 帧保持夹持。以下为 60 Hz 相邻采样的工作像素。''')
write('|对象|平面单轴最大|深度单轴最大|\n|---|---:|---:|')
for k,title in [('sheet','纸片与薄边'),('pad','指腹'),('joint','指节'),('palm','掌心与余指'),('wrist','手腕'),('sleeve','袖口与前臂'),('arm','肩肘'),('support','支撑手')]:
 write(f"|{title}|{a['xy-'+k]:.5f}|{a['depth-'+k]:.5f}|")
write(f"""
原有指尖最大对齐偏差 {a['anchor']:.6f}，夹持的解析切点偏差 {a['pinchScreen']:.3g}，腕袖间距变化 {a['wristGap']:.4f}。已检查 {g['collisions']['segments']} 条三维代理线段，穿过书封 {g['collisions']['cover']} 次，穿过纸片中面 {g['collisions']['page']} 次。该检查排除相切，只覆盖采样时的中心线与三角形。软组织体积、自碰撞、两帧之间的碰撞、真实摩擦力和袖布变形仍需验证。关节长度、深度、左右负载和阴影均为假设。反转纸面条带顺序后九处抽查最大变化 {max(p['diff'] for p in data('lab-pixels'))} 像素。

### 打断取舍

种子 93 的第九行末从第 {g['startTicks'][1]} 个 120 Hz 时点开始翻页。以下时间从该时点起算。每轮在首个呼唤后约 4.47 秒再次呼唤，连同寻行一并检查。两组均只在落页时推进一次。""")
write('|首个呼唤 / 秒|策略|呼唤次数|落页 / 秒|归位 / 秒|\n|---|---|---:|---:|---:|')
for sample in g['runs']:
 if sample['seed']!=93:continue
 policy='抬页后完成' if sample['policy']=='settle' else '原处停住'
 write(f"|{sample['at'] or '无'}|{policy}|{len(sample['events'])}|{sample['landAt']:.3f}|{sample['doneAt']:.3f}|")
write("""
诊断默认在准备阶段刹停，已经抬页就继续交接。这样可减少空中持页等待，同时允许目光转向呼唤者。代价是互动中可能已经换页。全阶段停住能完整保留原动作位置，长时间保持弯曲页片和抬臂的姿势较生硬。两者都服从显式暂停。取消在越脊前撤回并等待明确重试，过脊后完成单次落页。换姿或退出销毁旧实例并使先前令牌失效。后续由 A 线决定何时触发和采用何种策略，H 线只提供动作状态和事件接口。

[边界测试](logs/leaf-clock.log)覆盖阶段切换前后、重复打断和撤销。另有三次连续落页检查及暂停、切换、退出和旧令牌回放。当前解算受每帧 2.5 工作像素限制，运行速度仅供几何检查，尚未达到自然翻页的角色验收要求。

## 角色回归

[网格等价](logs/mesh-parity.json) 357833536 个坐标差异为零。六条示范轨迹相同，[42 张读回](logs/parity.json)逐像素一致，[P03 留出帧](logs/holdout.json)252 张相同。透明图像清单核对 834 项。[透明页](透明检查.html)可在白、深、棋盘三种背景检查发丝和指缝，发丝浅边仍保留。两段 ProRes 4444 均为 600 × 800、60 fps，解码 Alpha 最大差 1。

|绑定|层数|面积比|最大单轴|指尖偏差|腕袖变化|
|---|---:|---:|---:|---:|---:|""")
for k,v in data('rig-audit').items():
 d=v['motion']
 write(f"|{k}|{v['layers']}|{d['min']:.4f}–{d['max']:.4f}|{d['step']:.4f}|{d['tip']:.6f}|{d['wrist']:.4f}|")
write(f"""
[运行汇总](logs/summary.json) · [完整间隔](logs/study-1800.raw.json) · [资源](logs/memory.json) · [阶段记录](logs/checks.txt) · [清理](logs/cleanup.json)

本机 {r['system']}，Apple M4，Chrome {data('study-1800')['meta']['chrome']}，ANGLE Metal。P02 独占 {s['start']} 至 {s['end']}，时长按单调时钟。保留启动 420 帧以及原始交互后的完整常驻窗口。两段重叠，分别统计。无其他本项目的导出、模拟器、扫描和并行试验占用常驻窗口。其他用户程序保持原状。

|轨道|时长 / 秒|帧|FPS|P95 / ms|P99 / ms|最长 / ms|GL 错误|结果|
|---|---:|---:|---:|---:|---:|---:|---:|---|""")
for name,q in r['tests'].items():
 write(f"|{name}|{q['elapsed']:.3f}|{q['frames']}|{q['fps']:.3f}|{q['p95']:.2f}|{q['p99']:.2f}|{q['peak']:.1f}|{q['errors']}|{'通过' if q['passed'] else '失败'}|")
write(f"""
独占进程树 CPU 均值 {s['cpu']:.2f}%，RSS 采样中位 {r['memory']['study-1800']['medianMiB']:.2f} MiB，峰值 {s['rssPeakMiB']:.2f} MiB。本轮 CPU 均值与 RSS 中位高于 R07 的 15.22% 和 482.30 MiB。两次独立测量不能判定稳定退化。没有重启偶发波动专项。资源采样可能重复计算共享页，不含全部显存。

中文打断、接读的实时最大音频时钟差分别为 {data('exchange-36')['maxSkew']*1000:.2f} 和 {data('chapter-27')['maxSkew']*1000:.2f} ms。解码音频与参考混音相关性分别为 {data('exchange-decode')['correlation']:.6f} 和 {data('chapter-decode')['correlation']:.6f}，切断后检查区峰值为 {data('exchange-decode')['gapPeak']}。见 [控制回归](logs/controls.json)、[重复呼唤](logs/reentry.json)。

### Apple 端

[macOS](logs/native.log) · [iPhone 17 模拟器](logs/ios.log) · [跳转与清理](logs/clients.json)

|平台|轨道|三轮提交|最低 FPS|最差 P95 / ms|最差 P99 / ms|
|---|---|---|---:|---:|---:|""")
for device,tracks in r['apple'].items():
 for name,d in tracks.items():
  write(f"|{device}|{name}|{' / '.join(str(int(z)) for z in d['presented'])}|{min(d['fps']):.3f}|{max(d['p95']):.2f}|{max(d['p99']):.2f}|")
write("""
已装 iOS 26.5 runtime。两端各自核对整段 RGBA、取消、跳转、释放和十次长停顿。离屏图层提交不能证明真机屏幕逐帧呈现。未验收真机、正式安装、长期后台与休眠。

### 连续播放

本机 Chrome 以 1 倍速完整播放。角色每侧 600 × 800，另附 48 像素信息条。几何片为 1400 × 800。视频静音复播，声音另行核对。下表为播放器报告，文件帧数由独立解码核对。按播放中取回的连续画面和事件记录复核，未读取用户桌面。

|影片|帧数|首轮掉帧|复播掉帧|
|---|---:|---:|---:|""")
for name in 'reading pair chapter embrace drape together exchange turn'.split():
 k='playback' if name=='drape' else name+'-playback'
 d=data(k);repeat=data('repeat-'+k)['dropped'] if name in ('pair','reading','chapter','embrace') else '—'
 write(f"|[{name}](review/{name}.mp4)|{d['total']}|{d['dropped']}|{repeat}|")
write((W/'边界与复核.md').read_text())
(W/'验收.md').write_text('\n'.join(lines)+'\n')
