from catalog import W,S,F,pin,sha,sums,must
import os,sys,runpy,json
from playwright.sync_api import sync_playwright
R01=W.parent/'QIGUANG-H09-BODY-R01'
def verify01():
 must(sha(R01/'source.sha256')=='f19052b717e35c72753c12339ae48e8322d93fbc6b4eae090452c78c8b990550','R01 pin')
 for f,digest in sums(R01/'source.sha256').items():must(sha(R01/f)==digest,f)
R02=W.parent/'QIGUANG-H09-BODY-R02'
def verify02():
 must(sha(R02/'source.sha256')=='6252601c2af2b27fb79723dc0a9785d20fbd33f207df5b0e43177a9cb494d3d8','R02 pin')
 for f,digest in sums(R02/'source.sha256').items():must(sha(R02/f)==digest,f)
R03=W.parent/'QIGUANG-H09-BODY-R03'
def verify03():
 must(sha(R03/'source.sha256')=='893dace03604e1f83a82c6f7e6b8d2f30938ba1c8cb54b192ba057b50b8d4d4d','R03 pin')
 for f,digest in sums(R03/'source.sha256').items():must(sha(R03/f)==digest,f)
R04=W.parent/'QIGUANG-H09-BODY-R04'
def verify04():
 must(sha(R04/'source.sha256')=='b1a13ba6c4c1dff39ea6c1a027002fd0ac9ca44790de5ba4fca491cab851198d','R04 pin')
 must(sha(R04/'delivery.sha256')=='64d00dd0002b578670f7e6d3c78a88ee85dab13da2b7c4c713f51d64c3d40a03','R04 delivery')
 for f,digest in sums(R04/'source.sha256').items():must(sha(R04/f)==digest,f)
R05=W.parent/'QIGUANG-H09-BODY-R05'
def verify05():
 must(sha(R05/'source.sha256')=='40c725c7ef50071cf360f5bb399137ba82e7df2cfdcb4dff49a969c26345d81f','R05 pin')
 must(sha(R05/'delivery.sha256')=='bb2e90486d5b4916b486d36269dce66b251d5af1696682f7b86ba3f331393a45','R05 delivery')
 for f,digest in sums(R05/'source.sha256').items():must(sha(R05/f)==digest,f)
PREV=W.parent/'QIGUANG-H10-READ-R05'
def verify05read():
 BASE=PREV
 for key,h in zip(('source.sha256','delivery.sha256','logs/runtime.sha256','logs/native.sha256'),(
   'e9cf9648f89fcd21da63f048b93334e28b8c611143829215396b750e17b41efd','b32bedbeeeb6c7c1b9332b4d9e8a7cf3c0b17df66aadf7d4ad04cb10c040f985',
   'cb546c778699c17617f1a28d5e771581cc275f90f40f736f9e884e9fab5b2df2','ab67088e3dd352d4da9ac52da403e72db4267e799c6858d3640e54f222251640')):
  must(sha(BASE/key)==h,key)
 for f,h in sums(BASE/'source.sha256').items():must(sha(BASE/f)==h,f)
 verifyBook()
READ06=W.parent/'QIGUANG-H10-READ-R06'
locks06=dict(zip(('source.sha256','delivery.sha256','logs/runtime.sha256','logs/native.sha256'),(
 'dea82a3dc721fa06447cf4ef94c63866225bc9f849ebc08982be284e9e658f2e','d8d7dd11587f7bdb12b98689e8a54630d1adf02d8cae5e6d3e595e8b323edbbe',
 '68174058c683f2557fd1a0ca1e4a80ff7295e7b8926ff8f13c0fcda02bcc0307','85337b6b1b35b9ff783e025c254427e4c976b02f4b170e83d806651dd064b1cb')))
def verify06():
 for f,h in locks06.items():must(sha(READ06/f)==h,f)
 for f,h in sums(READ06/'source.sha256').items():must(sha(READ06/f)==h,f)
 verify05read()
READ07=W.parent/'QIGUANG-H10-READ-R07'
locks07={'source.sha256': '351e77d3386d9d7df3f5bea3acd5701087b4b3a5bf9320152e8f1de31ede0af6', 'delivery.sha256': 'fd88c5cf8698a722f850ca3773ad19b14b925acd707be8b4019042aaffd64a57', 'logs/runtime.sha256': 'e0f5dd4075eda1c5e1a4ab581cf013cc1cbc94f3e9beb049214b76213c9f0684', 'logs/native.sha256': 'ccb409c35b067d57f95d21479e76f2ae6bba608a65fc02bfc3b6cb5d0b5e1682'}
READ08=W.parent/'QIGUANG-H10-READ-R08'
locks08=dict(zip(('source.sha256','delivery.sha256','logs/runtime.sha256','logs/native.sha256'),(
 '99d5779726dc6e955e3accf4cb5ad8d3b9ecbee0e105137e5819d6aa01d4fd2f','6e23b07bf8a61eaf385a9f58eb6269475cf324300fefc86ea70d47b5a0f2fd91',
 '34d9e786964ebda4645d0298068188be2d08c629dee04566509e206eee3b9994','396a85ea96cc93f9a060b29682a35218c0f7bd679470b68b46b80293ff674f85')))
BASE=W.parent/'QIGUANG-H10-READ-R09'
locks=dict(locks08)
locks.update({'source.sha256':'fc7abe4a2d57be3f6559055ad72405d33ea92553f8b051540a253ba95327ab97','delivery.sha256':'1a6c5feab1368704a7c447809925d372688e0e5e0520cc3c0d52e212697567e3','logs/runtime.sha256':'a1799a5f38f34de242982ee614f451aeec986fc977b513b8c9127f42210439e1'})
READ09=BASE
locks09=locks
BASE=W.parent/'QIGUANG-H10-READ-R10'
locks={**locks09,'source.sha256':'5874642611952ccd90e8163bedf34b78c2bec2b4f7a9ac51fb2afe14b6a8abe7','delivery.sha256':'93ca0d6db7cf9787774cbf9e988963ea9073c34d7dabbfd1e62a0d1c242d8113','logs/runtime.sha256':'7d41cb863fc9a3f53360e37dce69af66a9b66eb77b55acd668be6e2b88988fee'}
READ10=BASE
locks10=locks
BASE=W.parent/'QIGUANG-H10-READ-R11'
locks={**locks10,'source.sha256':'f8fa773b455e83440a581303f7598f072786d62789652cd487de66f9f7693b42','delivery.sha256':'1401007f23612bf1233fd35d18027ab104943d71eab212e9e41277913d77f0b2','logs/runtime.sha256':'57320a8ee8b5aea5f7756068ddc1f0b36d19666ea2ecf62849417971042f139e'}
READ11=BASE
locks11=locks
BASE=W.parent/'QIGUANG-H10-READ-R12'
locks={f:h for f,h in zip(locks11,('6eb4ddc73b8f5166f6058b82a7133ac5460e1eb832d2de5465ace0bb6d238d7c','3cb906455b42075346c24507baa22e7f72d3162c9d70d4d407f8c7d58da27ac4','6ec73e345e1669f6f12c50e01b2c62a8077ced4407d8db88d357ef92f787a18e','0ac09dd49b761cabc64850fafddaa769efd976f499ef9e3a8260412b7832214e'))}
READ12=BASE
locks12=locks
BASE=W.parent/'QIGUANG-H10-READ-R13'
locks={'source.sha256':'49a3f4615a7c1efab24101a8ee2a315ba4c68be46befda808a8ba9d9cdbb127a',
       'delivery.sha256':'344573d4e9c841454742316bd76cb45d3e1412f4ad34591cd06b5df3ed4d708c',
       'logs/runtime.sha256':'1a3fe3144049907c0ebde2969fffc955736a3d74173a6939dfdc9f4226ec59d1',
       'logs/native.sha256':'c14347dea9be67dcc3b8fdddb72a5ca7f948b7b40bdd7bfec2233098670b619a'}
def verifyBase():
 for f,h in locks12.items():must(sha(READ12/f)==h,f)
 for f,h in sums(READ12/'source.sha256').items():must(sha(READ12/f)==h,f)
 for f,h in locks11.items():must(sha(READ11/f)==h,f)
 for f,h in sums(READ11/'source.sha256').items():must(sha(READ11/f)==h,f)
 for f,h in locks10.items():must(sha(READ10/f)==h,f)
 for f,h in sums(READ10/'source.sha256').items():must(sha(READ10/f)==h,f)
 for f,h in locks09.items():must(sha(READ09/f)==h,f)
 for f,h in sums(READ09/'source.sha256').items():must(sha(READ09/f)==h,f)
 for f,h in locks08.items():must(sha(READ08/f)==h,f)
 for f,h in sums(READ08/'source.sha256').items():must(sha(READ08/f)==h,f)
 for f,h in locks07.items():must(sha(READ07/f)==h,f)
 for f,h in sums(READ07/'source.sha256').items():must(sha(READ07/f)==h,f)
 for f,h in locks.items():must(sha(BASE/f)==h,f)
 for f,h in sums(BASE/'source.sha256').items():must(sha(BASE/f)==h,f)
 verify06()
BOOK=W.parent/'QIGUANG-H10-BOOK-R04'
def verifyBook():
 BASE=BOOK
 must(sha(BASE/'source.sha256')=='8a529312b708405719055d26c926d35486e40aacee87fddcb902eb1b2f34542d','H10 R04 source')
 must(sha(BASE/'delivery.sha256')=='bc7ac35af77ca4af1a08d09eb489489050bf42d2250a94e47737c0bd28200ecb','H10 R04 delivery')
 for f,h in sums(BASE/'source.sha256').items():must(sha(BASE/f)==h,f)
def prepare():
 verifyBase()
 verify05()
 verify04()
 verify03()
 verify02()
 verify01()
 must(sha(S/'logs/candidate.sha256')==pin,'R04 N')
 for k,v in sums(S/'logs/candidate.sha256').items():must(sha(S/k)==v,k)
 p=F/'inputs/reference.png'
 must(sha(p)=='ddc9d2c0651bdf03f1984a634c399b6d54661d808ce7877381a51e0b30906343','reference')
 try:
  os.chdir(S);m=runpy.run_path('preview.py');assets=m['assets']()
 finally:os.chdir(W)
 def extend(path,mark,insert):
  k='http://localhost/'+path
  mime,data=assets[k]
  must(data.count(mark)==1,path)
  assets[k]=(mime,data.replace(mark,insert))
 extend('',b'<link rel="preload" href="coast.png" as="image">',b'')
 extend('',b'<script type="module"',(W/'panel.html').read_bytes()+b'<script type="module"')
 # Keep the frozen assets on disk unchanged. Patch the loader only in the local adapter.
 def splice(path,start,end,body):
  js=assets['http://localhost/'+path][1]
  i=js.index(start);j=js.index(end,i)
  extend(path,js[i:j],body)
 extend('engine.mjs',b'import {installHair}',b"import {layers,vectors} from './upload.mjs';import {installHair}")
 for name,z,n in [('maps',0,36),('rmap',43,6),('extraMaps',36,7)]:
  extend('engine.mjs',f'gl.texSubImage3D(A,0,0,0,{z},224,224,{n},gl.RGBA,gl.FLOAT,Float32Array.from({name},x=>x/128));'.encode(),f'vectors(gl,{name},{z},{n});'.encode())
 splice('engine.mjs',b'const data=new Uint8Array(await new Response',b"make('centers'",b'''gl.texStorage3D(A,1,channels===4?gl.RGBA8:gl.R8,w,h,id==="edgeMask"?74:d);
  await layers(gl,file+'.gz',w,h,0,d,channels);
  if(id==='edgeMask')await layers(gl,'bridge/cleanTail.gz',w,h,37,37,1);
 }
 ''')
 extend('locks.mjs',b'export async function installHair',b"import {layers} from './upload.mjs';export async function installHair")
 splice('locks.mjs',b'const data=new Uint8Array(await new Response',b'const T=gl.TEXTURE_2D_ARRAY;',b'')
 splice('locks.mjs',b'gl.texSubImage3D(T,0,0,0,0,320',b'for(const k of [gl.TEXTURE_MIN_FILTER',b'''await layers(gl,'locks.gz',320,160,0,185,4);
 h.r03=await (await fetch('bridge/r03.json')).json();
 for(const [name,z,n] of [['ribbon',375,21],['rlocks',370,5],['fibres',185,185]])
  await layers(gl,'bridge/'+name+'.gz',320,160,z,n,4);
 ''')
 # Lips are a separate texture. They depend only on u,v, never on yaw or speech.
 extend('engine.mjs',b'function draw(pose){',b'let lipU,lipV;function draw(pose){')
 extend('engine.mjs',b'if(Math.abs(a)<5||u+v>0)upload(3,lips,[[u,v,0]]);',
        b'if((Math.abs(a)<5||u+v>0)&&(u!==lipU||v!==lipV)){upload(3,lips,[[u,v,0]]);lipU=u;lipV=v;}')
 # Skip hidden H08 slider writes while the H10 panel is mounted.
 extend('app.mjs',b'const lim=limits(v[0]);',b'if(!app.body){const lim=limits(v[0]);')
 extend('app.mjs',b'const rig=gpu.rig,begin',b'}const rig=gpu.rig,begin')
 extend('app.mjs',b"$('mode').textContent=modeName",b"if(app.body)return;$('mode').textContent=modeName")
 # The frontal composite and both angular shader paths share a binocular
 # command. A small inward bias follows the reading weight, never the face sign.
 extend('engine.mjs',b'[[r,x,y],[l,x,y]]',b'[[r,x+.54*(pose.page||0),y],[l,x-.54*(pose.page||0),y]]')
 # Keep the three frozen shader programs byte-identical outside reading.
 extend('engine.mjs',b'const t=a/5+18,k=Math.floor(t);',b'''const aperture=1-smooth(.32,.73,Math.max(r,l));
  const weight=(pose.page||0)*aperture;
  const t=a/5+18,k=Math.floor(t);''')
 # On angled plates the native iris is moved in the socket shader. Give
 # reading a little more travel without changing the head or blink assets.
 for uniform in [b'motion',b'd.motion']:
  extend('engine.mjs',b'gl.uniform4f('+uniform+b',r,l,x,y);',b'gl.uniform4f('+uniform+b',r,l,x*(1+1.38*weight),y*(1+1.66*weight));')
 extend('app.mjs',b"ui(app,show);play('demo');",b"ui(app,show);await (await import('./body.mjs')).mount(app,show);play('demo');")
 assets['http://localhost/r01.mjs']=('text/javascript',(R01/'body.mjs').read_bytes())
 assets['http://localhost/score.mjs']=('text/javascript',(W/'score.mjs').read_bytes())
 assets['http://localhost/body.mjs']=('text/javascript',(W/'body.mjs').read_bytes())
 for key in ['P03','P02']:
  for f,kind in [('atlas.png','image/png'),('layers.json','application/json')]:
   file='rig/'+key+'/'+f
   assets['http://localhost/'+file]=(kind,(W/file).read_bytes())
 assets['http://localhost/turn-contacts.json']=('application/json',json.dumps(json.loads((W/'contacts.json').read_text())['P02']).encode())
 assets['http://localhost/turn-atlas.png']=('image/png',(W/'turn-atlas.png').read_bytes())
 for f in ['close-clock.mjs','close-pose.mjs','page-scene.mjs','page-paint.mjs','folio.mjs','leaf-clock.mjs','calibration.mjs','timing.mjs','schedule.mjs','upload.mjs','reader.mjs','binding.mjs','turns.mjs','live.mjs','attention.mjs','company.mjs','cloth.mjs','torso.mjs','fields.mjs','panels.mjs','stance.mjs']:
  assets['http://localhost/'+f]=('text/javascript',(W/f).read_bytes())
 assets['http://localhost/front.png']=('image/png',p.read_bytes())
 return m['start']
def status(p):
 return p.evaluate('''()=>({mode:yaw.hair.mode,frames:yaw.count,gl:[yaw.gpu,yaw.gpu.eyes,yaw.gpu.lips,yaw.gpu.talk,yaw.body].map(g=>g.gl.getError()),size:[yaw.body.canvas.width,yaw.body.canvas.height],device:yaw.body.gl.getParameter(37446)})'''.replace('yaw.body.gl.getParameter(37446)',"(yaw.body.gl.getExtension('WEBGL_debug_renderer_info')&&yaw.body.gl.getParameter(37446))"))
if __name__=='__main__':
 with sync_playwright() as pw:
  test='--test' in sys.argv
  b,p=prepare()(pw,test)
  try:
   r=status(p);print(b.version,r,flush=True)
   must(not any(r['gl']) and r['mode']=='N',r)
   if test:p.screenshot(path='logs/ui.png')
   else:p.wait_for_event('close',timeout=0)
  finally:b.close()
