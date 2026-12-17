"""Quarantine a returned original. No path in this tool publishes or promotes art."""
from pathlib import Path
import argparse, io, json, hashlib, shutil, os
import numpy as np
import cv2
from PIL import Image, ImageCms, ImageOps

SIZE=(1024,1536)
# H03 full canvas. Exclusion is deliberately narrow around the star on the cover.
EDIT=[(642,410),(656,353),(776,318),(829,432),(763,621),(702,737),
      (550,730),(538,551),(617,542),(642,493),(678,448),(702,414)]
ROIS={'identity':(270,5,603,342),'shoulders':(225,333,545,391),
      'support':(406,457,551,569),'binding':(572,418,655,550),
      'palm':(642,404,810,569),'padsAndLeaf':(640,318,812,462),
      'wristAndSleeve':(544,510,754,734)}
PARTS='innerSleeve wrist palm curledFingers thumbPad nextPage shadow leafBack leafFront indexPad cuff'.split()
def digest(p):
 with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def read(p):
 with Image.open(p) as im:
  if im.width*im.height>48000000 or getattr(im,'n_frames',1)!=1:raise ValueError('single image only')
  profile=im.info.get('icc_profile')
  raw=ImageOps.exif_transpose(im)
  alpha=raw.convert('RGBA').getchannel('A')
  rgb=raw.convert('RGB')
  label='sRGB' if 'srgb' in im.info else 'untagged'
  if profile:
   src=ImageCms.ImageCmsProfile(io.BytesIO(profile))
   label=ImageCms.getProfileName(src).strip()
   rgb=ImageCms.profileToProfile(rgb,src,ImageCms.createProfile('sRGB'),outputMode='RGB')
  info=dict(format=im.format,size=im.size,oriented=rgb.size,mode=im.mode,profile=label,
            alphaRange=alpha.getextrema(),sha256=digest(p))
  return np.asarray(rgb),info

def allowed():
 mask=np.zeros(SIZE[::-1],np.uint8)
 cv2.fillPoly(mask,[np.array(EDIT,np.int32)],255)
 return mask

def register(base,raw,mask):
 # Only a global similarity is fitted. Never warp individual fingers to pass a check.
 gray=lambda im:cv2.cvtColor(im,cv2.COLOR_RGB2GRAY)
 sift=cv2.SIFT_create(nfeatures=5000)
 a,ad=sift.detectAndCompute(gray(base),255-mask)
 b,bd=sift.detectAndCompute(gray(raw),None)
 if ad is None or bd is None or len(b)<2:raise ValueError('no stable features')
 matches=[m for m,n in cv2.BFMatcher().knnMatch(ad,bd,k=2) if m.distance<.7*n.distance]
 if len(matches)<18:raise ValueError('too few matches')
 src=np.float32([b[m.trainIdx].pt for m in matches])
 dst=np.float32([a[m.queryIdx].pt for m in matches])
 mat,good=cv2.estimateAffinePartial2D(src,dst,method=cv2.RANSAC,ransacReprojThreshold=2)
 if mat is None or good.sum()<16:raise ValueError('unstable similarity')
 ok=good.ravel()>0
 pred=src@mat[:,:2].T+mat[:,2]
 errors=np.linalg.norm((pred-dst)[ok],axis=1)
 area=cv2.contourArea(cv2.convexHull(dst[ok]))/np.prod(SIZE)
 aligned=cv2.warpAffine(raw,mat,SIZE,borderValue=(255,255,255))
 support=cv2.warpAffine(np.full(raw.shape[:2],255,np.uint8),mat,SIZE)
 return aligned,dict(matrix=mat.tolist(),matches=len(matches),inliers=int(ok.sum()),
  coverage=float(area),median=float(np.median(errors)),p95=float(np.percentile(errors,95)),
  lost=float((support<250).mean()),rotation=float(np.degrees(np.arctan2(mat[1,0],mat[0,0]))))

def probe(a,b,point):
 x,y=map(round,point)
 crop=lambda image,r:image[y-r:y+r,x-r:x+r]
 template=crop(a,16)
 if template.std()<2:return dict(uncertain=True)
 scores=cv2.matchTemplate(crop(b,28),template,cv2.TM_CCOEFF_NORMED)
 _,score,_,(u,v)=cv2.minMaxLoc(scores)
 return dict(point=point,offset=[u-12,v-12],score=score,uncertain=bool(score<.85 or np.hypot(u-12,v-12)>2))

def check_layers(folder,target,mask,out):
 # Artist layers in aligned coordinates, back to front. The clean plate must
 # include the area hidden by the source hand. Do not reuse the source as fill.
 def layer(key):
  p=folder/(key+'.png')
  with Image.open(p) as im:
   if im.size!=SIZE or im.mode!='RGBA':raise ValueError('need full RGBA '+key)
   return im.copy()
 stack=layer('plate')
 counts={};seen=np.zeros(mask.shape,bool);overlap=0
 for key in PARTS:
  tile=layer(key);on=np.asarray(tile)[:,:,3]>5
  if on.sum()<12 or not (on&(mask>0)).any():raise ValueError('empty or misplaced '+key)
  counts[key]=int(on.sum());overlap+=int((seen&on).sum());seen|=on
  stack=Image.alpha_composite(stack,tile)
 stack.save(out/'composite.png')
 err=np.abs(np.asarray(stack)[:,:,:3].astype(float)-target).max(axis=2)
 return dict(counts=counts,overlap=overlap,outside=int((seen&(mask==0)).sum()),
    nonopaque=int((np.asarray(stack)[:,:,3]!=255).sum()),max=float(err.max()),
    mismatch=int((err>2).sum()),manual='inspect underpaint, pad contact and ordering in both poses')

def review(base_path,incoming,out,points,layers=None):
 out.mkdir(mode=0o700,parents=True,exist_ok=False)
 saved=out/('original'+incoming.suffix.lower())
 original=digest(incoming)
 shutil.copyfile(incoming,saved)
 if digest(saved)!=original:raise IOError('copy mismatch')
 saved.chmod(0o400)
 report={'decision':'quarantine','sha256':original,'flags':[]}
 def persist():(out/'review.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
 persist()
 try:
  base,report['reference']=read(base_path)
  raw,info=read(saved);report['candidate']=info
  if base.shape[:2]!=SIZE[::-1]:raise ValueError('unexpected reference')
  flags=report['flags']
  if info['size']!=SIZE or info['format']!='PNG':flags.append('size or format')
  if info['alphaRange']!=(255,255):flags.append('transparency')
  if 'srgb' not in info['profile'].lower():flags.append('verify colour profile')
  mask=allowed()
  aligned,reg=register(base,raw,mask)
  report['registration']=reg
  if reg['coverage']<.15 or reg['lost']>.02 or abs(reg['rotation'])>1 or reg['p95']>1.5:flags.append('framing')
  change=np.abs(base.astype(np.int16)-aligned).max(axis=2)
  def stats(sel):return {'mean':float(change[sel].mean()),'over12':float((change[sel]>12).mean())}
  report.update(internal=stats(mask>0),external=stats(mask==0))
  if report['external']['over12']>.01:flags.append('outside intended area')
  if report['internal']['over12']<.005:flags.append('no effective edit')
  report['anchors']={k:probe(base,aligned,p) for k,p in points.items()}
  if any(p['uncertain'] for p in report['anchors'].values()):flags.append('anchor drift or occlusion')
  heat=np.zeros_like(base);heat[:,:,0]=np.clip(change*5,0,255)
  heat[:,:,1]=np.where(mask,heat[:,:,0],0)
  for name,data in [('aligned',aligned),('delta',heat),('edit-zone',mask)]:
   Image.fromarray(data).save(out/(name+'.png'))
  report['regions']={}
  for key,(x,y,r,b) in ROIS.items():
   box=np.s_[y:b,x:r]
   pair=np.concatenate([a[box] for a in (base,aligned,heat)],axis=1)
   report['regions'][key]=stats(box)
   Image.fromarray(pair).save(out/(key+'.png'))
  if layers:
   result=report['layers']=check_layers(layers,aligned,mask,out)
   if result['nonopaque'] or result['mismatch'] or not result['overlap'] or result['outside']:flags.append('layer continuity')
  else:flags.append('layers pending')
  report['manual']=['identity and line quality','support hand, shoulder line and cover corners',
   'one leaf, pad order, palm anatomy, wrist and inner cuff','occluded paint, separation and rig continuity']
  return report
 except Exception as error:
  report['error']=str(error)
  raise
 finally:persist()

if __name__=='__main__':
 os.umask(0o077)
 cli=argparse.ArgumentParser()
 for name in ['reference','candidate','output']:cli.add_argument(name,type=Path)
 cli.add_argument('--layers',type=Path)
 args=cli.parse_args()
 data=json.loads(Path('contacts.json').read_text())['P02']
 if digest(args.reference)!=data['sha256']:raise ValueError('P02 digest')
 pts={f'cover{i}-{j}':p for i,q in enumerate(data['covers']) for j,p in enumerate(q)}
 pts.update({f'support{i}':c['pixel'] for i,c in enumerate(data['hands'][0]['contacts'])})
 pts.update(shoulderL=[316,364],shoulderR=[512,364],eye=[466,258])
 print(review(args.reference,args.candidate,args.output,pts,args.layers)['flags'])
