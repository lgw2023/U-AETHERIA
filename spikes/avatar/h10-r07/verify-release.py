from viewer import *
from catalog import load,q
from urllib.parse import unquote
import re,subprocess
verifyBase();verify05()
lock=W/'logs/runtime.sha256'
must(sha(lock)=='e0f5dd4075eda1c5e1a4ab581cf013cc1cbc94f3e9beb049214b76213c9f0684','R07 runtime changed')
must((W/'r01.mjs').is_symlink() and (W/'r01.mjs').resolve()==R01/'body.mjs','r01 symlink')
for f,h in sums(lock).items():must(sha(W/f)==h,f)
must(sha(W/'logs/native.sha256')=='ccb409c35b067d57f95d21479e76f2ae6bba608a65fc02bfc3b6cb5d0b5e1682','native runtime')
for f,h in sums(W/'logs/native.sha256').items():must(sha(W/f)==h,f)
must(sha(BOOK/'logs/runtime.sha256')=='b7c3919b6ccd65aeeebf2d07b9e4228d81202ec3a8346d9bbfdedd0264bc1cd7','R04 runtime lock')
for key,base,lists in [('H10-R06',BASE,['source.sha256','delivery.sha256','logs/runtime.sha256','logs/native.sha256']),('H10-R04',BOOK,['source.sha256','delivery.sha256','logs/runtime.sha256']),('H10-R03',q('10-CAPE-R03'),['source.sha256','delivery.sha256']),('H08',S,['SHA256SUMS'])]:
 with (W/f'logs/{key}-after.txt').open('w') as out:
  for f in lists:subprocess.run(['shasum','-a','256','-c',f],cwd=base,stdout=out,check=True)
for doc in W.glob('*.md'):
 for f in re.findall(r'\]\(([^)]+)\)',doc.read_text()):must((W/unquote(f)).is_file(),f)
stages={}
for line in (W/'logs/checks.txt').read_text().splitlines():
 t,k,c=line.split()
 stages[k]=c
for k in ('residency sanity solo interaction chapter embrace movies regression motion controls buttons timing social launch previous archive tracking surface pair overview layers alpha contact native crossover memory single transitions cape book ios transparent binding pixels gaps rig-audit scenes mapping gap summary pack clients open-alpha open-transparent color bookmarks parity reentry intervals overlaps parallel load-film recorder binocular eyes cold-pair leaf leaf-ui holdout timeline native-metrics mesh-parity identity fresh-boot boot-pair baseline first pair-build rank segments loading diagnosis baseline-reading charts chart-test process-clock').split():
 must(stages.get(k)=='0',k)
for f in ('study-1800','study-45','study-45-load','chapter-27','exchange-36','embrace-19'):
 r=load(W/f'logs/{f}.json')
 must(r['passed'] and r['prop']==('P02' if f.startswith(('study','chapter')) else 'P03') and r['pre'][1:]==r['post'][1:]==[23,17] and r['meta']['lock']==sha(lock),f)
 if f=='study-1800':must(r['elapsed']>=1800 and r['lastMark']['calls']==24 and r['lastMark']['line']>300,'P02 reading')
for f,n in dict(together=44,exchange=35,fixed=23,drape=28,pair=23,embrace=19,reading=23,chapter=27).items():
 data=load(W/f'logs/{f}-decode.json')['streams'][0]
 must(data['avg_frame_rate']=='60/1' and int(data['nb_read_frames'])==60*n,f)
 if f=='fixed':continue
 tag='playback' if f=='drape' else f+'-playback'
 for stage,prefix in [('watch-',''),('normal-','repeat-')][:2 if f in ['pair','reading','chapter','embrace'] else 1]:
  p=load(W/f'logs/{prefix}{tag}.json')
  must(stages[stage+f]=='0' and p['rate']==1 and p['total']==60*n and p['dropped']<n and p['width']==(1200 if f=='pair' else 600),f)
must(sha(W/'review/fixed.mp4')==sha(BASE/'review/reading.mp4'),'R06 original')
must(load(W/'logs/long-summary.json')['uniqueWindows']==112,'cycle')
cross=load(W/'logs/crossover.json')
must([r['stats']['label'] for r in cross]==['R06','R07','R07','R06','R07','R06','R06','R07'] and not any(r['stats']['remaining'] for r in cross),'short runs')
for path in ['alpha','open-alpha']:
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
must(len(load(W/'logs/holdout.json')['R07'])==252 and load(W/'logs/mesh-parity.json')['unequal']==0,'mesh')
must(len(load(W/'logs/cleanup.json')['deviceSetsRemoved'])==9,'cleanup')
must(not load(W/'logs/surface.json')['mismatches'],'no-book parity')
must(load(W/'logs/audit.json')['verified']==762,'archive')
must(all(len(row['early']['rows'])==420 and row['css']==[600,800] for row in cross),'startup')
for row in load(W/'logs/first.json'):must(row['nChanged']==0,'first frame')
for frame in load(W/'logs/parity.json')['frames'].values():must(frame['exact'],'pose mismatch')
must(len(load(W/'logs/boot-pair.json')['boot-pair']['raw'])==8,'fresh devices')
for k in ['ios','native']:
 must((W/f'logs/{k}.log').read_text().count('PASS full index')==2,'index parity')
for f in 'reader.mjs turns.mjs attention.mjs binding.mjs company.mjs leaf.js 补绘提示词.txt'.split():
 must(sha(W/f)==sha(BASE/f),f)
for p in (W/'rig').rglob('*'):
 if p.is_file():must(sha(p)==sha(BASE/p.relative_to(W)),p)
must((W/'logs/identity.log').read_text().count(': OK')==834,'transparent identity')
print(stages,'PASS')
