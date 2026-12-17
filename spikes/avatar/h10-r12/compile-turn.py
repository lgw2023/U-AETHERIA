"""Pack local, registered H03 texture regions into unused rows of the P02 atlas."""
import cv2,json,hashlib
import numpy as np
from PIL import Image
from pathlib import Path
from scipy.ndimage import distance_transform_edt
root=Path(__file__).resolve().parent
def digest(p):return hashlib.sha256((root/p).read_bytes()).hexdigest()
def load(path):return np.array(Image.open(root/path).convert('RGB'))
src=load('release/aligned.png')
pick=load('intake/aligned.png')
assert src.shape==pick.shape==(1536,1024,3)
assert digest('release/original.jpeg')=='32514e278253e1354011f56478e19d1b1acdfa1877de9b6f909a521284b50812'
h,w=src.shape[:2]
def shape(txt):
 mask=np.zeros((400*4,300*4),np.uint8)
 pts=np.array(list(map(float,txt.split()))).reshape(-1,2)
 cv2.fillPoly(mask,[np.rint((pts-[540,300])*4).astype('int32')],255)
 a=np.zeros((h,w),np.uint8)
 a[300:700,540:840]=cv2.resize(mask,(300,400),interpolation=cv2.INTER_AREA)
 return a
# Source coordinates, including the original shadow along the wrist. The cuff
# seam is internal, with a shared band along the forearm for skinning.
index=shape('724.5 350.5 734 347 742 342 747 341 759 340 767 338 770 339 777 350 787 366 779 368 765 364 761 354 752 354 740 357 734 358 729 357 726 355')
thumb=shape('730 366 733 357 740 357 743 364 747 374 739 382 734 378')
arm=shape('578 590 597 578 627 563 647 545 684 531 701 519 728 451 748 414 755 392 744 383 738 378 742 376 755 364 760 360 765 360 785 364 792 367 794 370 794 380 799 385 799 393 802 401 802 405 798 412 784 437 777 447 773 456 777 461 789 481 797 498 801 512 801 524 797 532 787 544 778 553 778 580 775 604 772 619 768 628 763 631 741 637 712 644 694 651 666 659 650 665 643 662 628 651 615 641 605 631 595 619 581 599')
# Exclude all purple book ink to the left of the slanted fore edge. Narrow
# padding behind it carries only local wrist and sleeve colours.
missing=shape('568 528 695 376 751 386 758 390 697 524 651 536 619 562 596 585 579 596 566 593')
inside=(arm>160)&(missing==0)&(src.min(axis=2)<240)
nearest=distance_transform_edt(~inside,return_distances=False,return_indices=True)
fill=(arm>0)&(missing>0)
color=src.copy()
color[fill]=src[tuple(nearest[:,fill])]
# Outside white is the original background. Only the antialiased perimeter
# is affected by the matte. Preserve highlights within each part.
sheet=np.zeros((600,1024,4),np.uint8)
parts={}
def put(key,rgb,m,box,u,v):
 x,y,X,Y=box
 a=m[y:Y,x:X].copy()
 col=rgb[y:Y,x:X]
 out=np.dstack((col,a))
 sheet[v:v+Y-y,u:u+X-x]=out
 parts[key]=dict(box=box,uv=[u,v+424],samples=int((a>0).sum()))
put('sleeveAndPalm',color,arm,[570,350,810,670],4,4)
put('thumb',src,thumb,[715,330,805,392],252,4)
put('index',src,index,[715,330,805,392],352,4)
# Original raised pose reveals the foil hidden under the resting fingers.
cover=shape('618 469 719 438 741 429 707 512 611 546')
put('binding',pick,cover,[606,424,750,552],456,4)
# Page relief uses a continuous, softly lit ramp. Cast and edge marks use
# the actual median colours of the measured paper.
ramp=np.zeros((256,256,4),np.uint8)
for row in range(256):
 for col in range(256):
  t=col/255
  rgb=np.array([255,239,213])*(1-t)+np.array([222,168,133])*t
  if row<3:rgb=[183,125,91]
  elif row<6:rgb=[255,246,217]
  ramp[row,col]=[*rgb,255]
sheet[4:260,650:906]=ramp
assert not np.asarray(Image.open(root/'rig/P02/atlas.png'))[424:,:,3].any()
Image.fromarray(sheet).save(root/'turn-atlas.png')
out=dict(inputs={p:digest(p) for p in ['release/aligned.png','intake/aligned.png','rig/P02/atlas.png']},parts=parts,edgePadding=int(fill.sum()),hash=digest('turn-atlas.png'))
(root/'logs/parts.json').write_text(json.dumps(out,indent=2))
print(parts)
