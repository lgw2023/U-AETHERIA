import os,sys,time,datetime,json,subprocess as sp
from pathlib import Path
def now():return datetime.datetime.now(datetime.timezone.utc).isoformat()
folder,mode,binary,*args=sys.argv[1:]
root=Path.cwd()
base=root/folder
base.mkdir()
with (base/'status').open('x') as f,(base/'rss').open('x') as rss,(base/'output').open('xb') as log:
 if mode=='--pipe':
  r,w=os.pipe()
  os.set_blocking(w,False)
  n=0
  for size in (4096,1):
   try:
    while n<1048576:n+=os.write(w,b'Z'*size)
   except BlockingIOError:pass
  assert n==65536
  os.set_blocking(w,True)
 p=sp.Popen([Path(binary),*args,mode],stdout=w if mode=='--pipe' else log,stderr=sp.STDOUT,cwd=base)
 if mode=='--pipe':os.close(w)
 start=time.monotonic()
 print(now(),p.pid,file=f,flush=True)
 while p.poll() is None:
  rec=sp.run(['ps','-o','rss=,%cpu=,time=','-p',str(p.pid)],capture_output=True,text=True)
  print(time.monotonic()-start,rec.stdout.strip(),file=rss,flush=True)
  try:p.wait(timeout=5)
  except sp.TimeoutExpired:pass
 print(now(),p.returncode,time.monotonic()-start,file=f,flush=True)
 try:os.kill(p.pid,0)
 except ProcessLookupError:print('gone',file=f)
 if mode=='--pipe':
  data=b""
  while True:
   part=os.read(r,1048576)
   if not part:break
   data+=part
  os.close(r)
  print("prefill",n,"read",len(data),"unchanged",data==b"Z"*n,file=f)
  assert data==b"Z"*n
 sys.exit(p.returncode)
