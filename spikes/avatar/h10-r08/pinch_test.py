"""Only generated geometric fixtures. Never reads the character archive."""
from pathlib import Path
from tempfile import TemporaryDirectory
import cv2
import numpy as np
from PIL import Image
from pinch import PARTS,SIZE,review,digest,check_layers,allowed

def run(d):
 base=np.full((*SIZE[::-1],3),255,np.uint8)
 rng=np.random.default_rng(93)
 for x,y in rng.integers([40,40],[980,1500],size=(600,2)):
  cv2.circle(base,(int(x),int(y)),int(rng.integers(4,23)),tuple(map(int,rng.integers(24,210,3))),-1)
 ref=d/'ref.png'
 Image.fromarray(base).save(ref)
 points={'stable':[320,360]}
 same=review(ref,ref,d/'same',points)
 assert 'no effective edit' in same['flags']
 edited=base.copy()
 cv2.rectangle(edited,(691,380),(744,410),(50,180,130),-1)
 cv2.rectangle(edited,(140,890),(332,1140),(80,80,140),-1)
 mat=cv2.getRotationMatrix2D((512,768),.6,1.003)
 mat[:,2]+=[5,-3]
 shifted=cv2.warpAffine(edited,mat,SIZE,borderValue=(255,255,255))
 test=d/'test.png';Image.fromarray(shifted).save(test)
 r=review(ref,test,d/'shifted',points)
 assert r['sha256']==digest(test)==digest(d/'shifted/original.png')
 assert np.max(np.abs(cv2.invertAffineTransform(mat)-r['registration']['matrix']))<.4
 assert 'outside intended area' in r['flags'] and r['decision']=='quarantine'
 try:review(ref,test,d/'shifted',points)
 except FileExistsError:pass
 else:raise AssertionError('overwrote original')
 blank=d/'blank.png'
 Image.new('RGB',SIZE,'white').save(blank)
 try:review(ref,blank,d/'bad',points)
 except ValueError:assert digest(d/'bad/original.png')==digest(blank)
 else:raise AssertionError('blank accepted')
 stack=Image.fromarray(base).convert('RGBA')
 stack.save(d/'plate.png')
 for i,key in enumerate(PARTS):
  part=Image.new('RGBA',SIZE)
  part.paste((i*20,42,20,240),(700+i*2,383,735+i*2,401))
  part.save(d/(key+'.png'));stack=Image.alpha_composite(stack,part)
 target=np.asarray(stack)[:,:,:3]
 clean=check_layers(d,target,allowed(),d)
 assert clean['max']==clean['nonopaque']==clean['outside']==0 and clean['overlap']>0
 assert check_layers(d,base,allowed(),d)['mismatch']>0
 Image.new('RGBA',SIZE).save(d/'thumbPad.png')
 try:check_layers(d,target,allowed(),d)
 except ValueError as e:assert 'thumbPad' in str(e)
 else:raise AssertionError('missing pad')
 print('PASS similarity, external changes, blank, immutability, composite, missing finger',r['registration'])

if __name__=='__main__':
 with TemporaryDirectory() as path:run(Path(path))
