from viewer import *
from catalog import load,q
from urllib.parse import unquote
import re,subprocess
verifyBase();verify05()
lock=W/'logs/runtime.sha256'
must(sha(lock)=='1a3fe3144049907c0ebde2969fffc955736a3d74173a6939dfdc9f4226ec59d1','R13 runtime changed')
must((W/'r01.mjs').is_symlink() and (W/'r01.mjs').resolve()==R01/'body.mjs','r01 symlink')
for f,h in sums(lock).items():must(sha(W/f)==h,f)
must(sha(W/'logs/native.sha256')=='c14347dea9be67dcc3b8fdddb72a5ca7f948b7b40bdd7bfec2233098670b619a','native runtime')
for f,h in sums(W/'logs/native.sha256').items():must(sha(W/f)==h,f)
must(sha(BOOK/'logs/runtime.sha256')=='b7c3919b6ccd65aeeebf2d07b9e4228d81202ec3a8346d9bbfdedd0264bc1cd7','R04 runtime lock')
for key,base,lists in [('H10-R12',BASE,['source.sha256','delivery.sha256','logs/runtime.sha256','logs/native.sha256']),('H10-R04',BOOK,['source.sha256','delivery.sha256','logs/runtime.sha256']),('H10-R03',q('10-CAPE-R03'),['source.sha256','delivery.sha256']),('H08',S,['SHA256SUMS'])]:
 with (W/f'logs/{key}-after.txt').open('w') as out:
  for f in lists:subprocess.run(['shasum','-a','256','-c',f],cwd=base,stdout=out,check=True)
for doc in W.glob('*.md'):
 for f in re.findall(r'\]\(([^)]+)\)',doc.read_text()):
  if f not in ('source.sha256','delivery.sha256'):must((W/unquote(f)).is_file(),f)
stages={}
for line in (W/'logs/checks.txt').read_text().splitlines():
 t,k,c=line.split()
 stages[k]=c
for k in ('panel margin close-active close-clock close-rig close-clients close-alpha close-transparent continuity finish-film watch-finish watch-snap watch-finish-pair base-portrait base-spread base-knock portrait page-active page-clock skin page-pixels turn-alpha turn-transparent residency sanity solo interaction chapter embrace movies regression motion controls buttons timing social launch previous archive tracking surface pair overview layers alpha contact native memory single transitions cape book ios transparent binding pixels gaps rig-audit scenes mapping gap summary pack clients open-alpha open-transparent color bookmarks parity reentry intervals overlaps parallel load-film recorder binocular eyes leaf leaf-ui holdout timeline native-metrics mesh-parity identity baseline first flight swept brake shortfall atlas tempo handoff base-tempo base-turn base-reading base-pair base-chapter paper leaf-clock recovery pace moving-rig trial build-lab lab-ui pinch lab-film watch-turn').split():
 must(stages.get(k)=='0',k)
for k in 'group-web group-apple group-final-web group-after progress report'.split():
 must(stages.get(k)=='0',k)
summary=load(W/'logs/summary.json')
must(summary['runtime']==sha(lock),'summary runtime')
for f in ('study-1800','study-45','study-45-load','chapter-27','exchange-36','embrace-19'):
 r=load(W/f'logs/{f}.json')
 must(r['passed'] and r['prop']==('P02' if f.startswith(('study','chapter')) else 'P03') and r['pre'][1:]==r['post'][1:]==[23,17] and r['meta']['lock']==sha(lock),f)
 must(r['fps']>=59.5 and r['percentiles'][1]<=18.5 and r['percentiles'][2]<=20 and not any(r['errors']),f+' pacing')
 must(summary['tests'][f]['frames']==r['n'] and summary['tests'][f]['fps']==r['fps'],f+' summary')
 if f=='study-1800':must(r['elapsed']>=1800 and r['lastMark']['calls']==24 and r['lastMark']['line']>300,'P02 reading')
for f,n in dict(together=44,exchange=35,fixed=23,drape=28,pair=23,embrace=19,reading=23,chapter=27).items():
 data=load(W/f'logs/{f}-decode.json')['streams'][0]
 must(data['avg_frame_rate']=='60/1' and int(data['nb_read_frames'])==60*n,f)
 if f=='fixed':continue
 tag='playback' if f=='drape' else f+'-playback'
 for stage,prefix in [('watch-',''),('normal-','repeat-')][:2 if f in ['pair','reading','chapter','embrace'] else 1]:
  p=load(W/f'logs/{prefix}{tag}.json')
  must(stages[stage+f]=='0' and p['rate']==1 and p['total']==60*n and p['dropped']<n and p['width']==(1200 if f=='pair' else 600),f)
must(sha(W/'review/fixed.mp4')==sha(BASE/'review/reading.mp4'),'R12 original')
must(load(W/'logs/long-summary.json')['uniqueWindows']==112,'cycle')
for path in ['alpha','open-alpha','turn-alpha','close-alpha']:
 strip=W/'review'/path
 clip=load(strip/'clip.json')
 must(len(clip['frames'])==(180 if path=='alpha' else 600) and len(clip['masters'])==5,path)
 must((strip/'fast/index.v1').stat().st_size==36+64*len(clip['frames']),'index')
 must((strip/'fast'/(clip['frames'][0]['hash']+'.rgba')).stat().st_size==600*800*4,'poster')
 for row in clip['frames']:must((strip/'fast'/(row['hash']+'.lz4')).is_file(),'fast frame')
 for row in clip['frames']+clip['masters']:must(sha(strip/row['file'])==row['hash'],'alpha')
for k in ['native','ios']:
 must(load(W/'logs/clients.json')[k]['pacedSubmissionPassed'],k)
 log=(W/f'logs/{k}.log').read_text()
 must(log.count('PASS cold pixels')==(3 if k=='ios' else 2),'first frame')
 for word,n in [('demands 180 presented 180',3),('demands 600 presented 600',3),('pending at tick 0',6),('exact decoded RGBA frames',2),('PASS seek, pause, resize, release',2),('ready 0 pending 0',2),('temporary bytes 0',6)]:
  must(log.count(word)==n,(k,word))
for label in ('gap','ios'):must('PASS 10 long skips' in (W/f'logs/{label}.log').read_text(),label)
must(len(load(W/'logs/holdout.json')['R13'])==252 and load(W/'logs/mesh-parity.json')['unequal']==0,'mesh')
must(len(load(W/'logs/cleanup.json')['deviceSetsRemoved'])==1,'cleanup')
must(not load(W/'logs/surface.json')['mismatches'],'no-book parity')
must(load(W/'logs/audit.json')['verified']==762,'archive')
must(len(load(W/'logs/study-1800.json')['startup']['rows'])==420,'startup')
for row in load(W/'logs/first.json'):must(row['nChanged']==0,'first frame')
for frame in load(W/'logs/parity.json')['frames'].values():must(frame['exact'],'pose mismatch')

for k in ['ios','native']:
 must((W/f'logs/{k}.log').read_text().count('PASS full index')==2,'index parity')
for f in 'attention.mjs company.mjs leaf.js 补绘提示词.txt'.split():
 must(sha(W/f)==sha(BASE/f),f)
for p in (W/'rig').rglob('*'):
 if p.is_file():must(sha(p)==sha(BASE/p.relative_to(W)),p)
must((W/'logs/identity.log').read_text().count(': OK')==834,'transparent identity')
trial=load(W/'logs/trial.json')
must(len(trial['runs'])>=16 and all(r['after'][0]==9 and r['after'][3]==r['mark'][3]+1 for r in trial['runs']),'page')
must(max(v for k,v in trial['maxima'].items() if k.startswith(('xy-','depth-')))<2.5,'trajectory')
must(trial['maxima']['wristGap']<1.5 and trial['maxima']['pinchScreen']<.1,'grasp')
must(sha(W/'lab-data.js')==load(W/'logs/lab-lock.json')['lab-data.js'],'lab bundle')
for f,h in load(W/'logs/lab-lock.json').items():must(sha(W/f)==h,f)
for name in ['turn','tempo','atlas']:
 playback=load(W/f'logs/{name}-playback.json')
 must(stages['watch-'+name]=='0' and playback['total']==(600 if name=='atlas' else 1140) and playback['rate']==1,name)
must(load(W/'intake/visible.json')['sha256']==sha(W/'intake/original.jpeg')==load(W/'intake/review.json')['sha256'],'intake')
collisions=trial['collisions']
must(collisions['segments']>0 and collisions['cover']==collisions['page']==0,'centre lines')
m=trial['metrics']
must(.55<=m['minRatio']<=m['maxRatio']<=1.55 and m['negative'] and m['positive'],'sheet')
must([x['mark'][0] for x in trial['repeated'] if x['kind']=='land']==[8,17,26],'three turns')
must(not any(x['diff'] for x in load(W/'logs/lab-pixels.json')),'depth order')
must(all(t['passed'] for t in load(W/'logs/summary.json')['tests'].values()),'summary')
if (W/'logs/first-ios').exists():
 initial=load(W/'logs/first-ios/deleted.json')
 must(not initial['remaining'] and not (W/'tmp'/initial['name']).exists(),'first device cleanup')
 must(not load(W/'logs/first-ios/clients.json')['ios']['pacedSubmissionPassed'],'preserve initial failure')
tempo=load(W/'logs/tempo.json')
must(tempo['uniform']['frames']==tempo['candidate']['frames'] and tempo['candidate']['above']==0,'time budget')
must(tempo['candidate']['duration']==trial['flow']['times']['read']==trial['runs'][0]['doneAt'],'clock')
must(all(row['min']>=.55 and row['max']<=1.55 and row['step']<2.5 and row['anchor']<.1 and row['wrist']<1.5 for row in load(W/'logs/rig-motion.json')),'carrier')
must(len(trial['cancel'])==6 and len(trial['runs'])==20,'tracks')
must(sum(x['count'] for k,x in load(W/'logs/baseline.json').items() if k.endswith('sha256'))==5006,'baseline count')
must(sha(W/'release/original.jpeg')==sha(next((W/'originals').glob('*.jpeg')))==load(W/'release/review.json')['sha256'],'original')
flight=load(W/'logs/flight.json')
must(flight['chord']>flight['width'] and flight['cases'][0]['result']=='left' and flight['cases'][3]['result']=='right' and flight['cases'][-1]['result']=='left','flight')
sweeps=load(W/'logs/swept.json')
must(len(sweeps)==26 and all(x['clear'] and not x['issues'] for x in sweeps),'sweeps')
must(tempo['candidate']['frames']<tempo['baseline']['frames']==511,'speed')
must(flight['edge']<flight['spine']<flight['foot']<trial['flow']['times']['release'],'two corners before release')
must(m['maxTwist']>5 and m['over']>0 and trial['maxima']['pushScreen']<.1,'guide')
brake=load(W/'logs/brake.json')
must(brake['rawPeak']>2.5>brake['brakedPeak'] and brake['assist']<brake['work']*.001 and brake['final']<.01,'braking')
must(len(load(W/'logs/shortfall.json'))==6,'retry')
must(len(load(W/'logs/handoff.json'))==6,'release conditions')
for f in ['atlas','turn','tempo']:
 stream=load(W/f'logs/{f}-decode.json')['probe']['streams'][0]
 must(stream['avg_frame_rate']=='60/1' and int(stream['nb_read_frames'])==(600 if f=='atlas' else 1140),f)
must(stages.get('duet')=='0','duet')
for name,n,calls in [('gaze',600,0),('answer',1140,2)]:
 track=load(W/f'logs/{name}-track.json')
 must(len(track['rows'])==n and all(x['same'] for x in track['rows']),'linked vectors')
 must(track['calls']==calls and track['count']==1 and track['end']=='read',name)
 playback=load(W/f'logs/{name}-playback.json')
 must(stages['watch-'+name]=='0' and playback['rate']==1 and playback['total']==n,name)
skin=load(W/'logs/skin.json')
must(max(skin['speed'].values())<2.5 and len(skin['rows'])==26,'skin speed')
for row in skin['rows']:
 must(.55<=row['min']<=row['max']<=1.55 and row['grip']<.1 and row['wrist']<1.5,'hand')
must(load(W/'logs/parts.json')['hash']==sha(W/'turn-atlas.png'),'atlas')
must(load(W/'logs/page-pixels.json')['clearance']['right']>0,'border')
must(load(W/'logs/turn-transparent.json')['maxAlphaError']<=2,'alpha round trip')
must(load(W/'logs/long-summary.json')['last']['landed']>=33,'continuous page count')
for f,n in [('portrait',600),('before',600),('spread',600),('knock',1140)]:
 stream=load(W/f'logs/{f}-decode.json')
 play=load(W/f'logs/{f}-playback.json')
 must(stream['avg_frame_rate']=='60/1' and int(stream['nb_read_frames'])==n and stream['height']==1696,f)
 must(stages['watch-'+f]=='0' and play['rate']==1 and play['total']==n and play['width']==(1200 if f=='spread' else 600),f)
 if f in ('portrait','knock'):
  track=load(W/f'logs/{f}-track.json')
  must(track['calls']==(2 if f=='knock' else 0) and track['count']==1 and track['end']=='read' and len(track['rows'])==n,f)
for k in ('native','ios'):
 must('sequence turn-alpha' in (W/f'logs/{k}.log').read_text(),k)
must(tempo['candidate']['frames']==498 and tempo['stages']['land'][1]==490/60,'retime')
for f in ('finish','snap','finish-pair'):
 stream=load(W/f'logs/{f}-decode.json')
 play=load(W/f'logs/{f}-playback.json')
 must(stream['avg_frame_rate']=='60/1' and int(stream['nb_read_frames'])==600 and stream['height']==1696,f)
 must(play['rate']==1 and play['total']==600 and play['width']==(1200 if f=='finish-pair' else 600) and play['height']==848 and play['dropped']<10,f)
poses=load(W/'logs/finish-track.json')
must([r.get('close') for r in poses[60:391]]==[i/60 for i in range(331)] and poses[-1]['kind']=='listen','close pose')
must(load(W/'logs/close-transparent.json')['maxAlphaError']<=2,'close alpha')
rigs=load(W/'logs/close-rig.json')
must(len(rigs)==6 and all(max(row['steps'].values())<2.5 and all(.55<=a<=b<=1.55 for a,b in row['area'].values()) for row in rigs),'hinges')
for platform in ('native','ios'):
 results=load(W/'logs/close-clients.json')[platform]
 must(len(results)==3 and all(r['frames']==600 and r['passed'] for r in results),platform)
for label,base in [('R12',BASE),('R13',W)]:
 cpu=load(W/f'logs/cpu/{label}-study-48.json')
 must(cpu['passed'] and cpu['meta']['lock']==sha(base/'logs/runtime.sha256'),label+' CPU comparison')
motion=load(W/'logs/continuity.json')['wrist']
for phase in ('release','grasp'):
 for i in range(2):
  must(motion['R13'][phase][i]['peak']<motion['R12'][phase][i]['peak'],'hand and cuff peak')
must(all(c=='0' for c in stages.values()),'latest stage failure')
print(stages,'PASS')
