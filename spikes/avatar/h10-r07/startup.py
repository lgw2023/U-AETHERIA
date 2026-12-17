"""Instrument the same frame boundaries from the first synchronous draw, before any clicks."""
import time
def attach(start,seed=None,pixels=False):
 assets=start.__defaults__[-1].__globals__['assets']()
 def patch(key,a,b):
  k='http://localhost/'+key
  mime,s=assets[k];assert s.count(a)==1,a
  assets[k]=mime,s.replace(a,b)
 if seed is not None:
  patch('live.mjs',b'crypto.getRandomValues(new Uint32Array(1))[0]',str(seed).encode())
 patch('studio/realtime-player.mjs',b'this.ticks = 0;',b'this.ticks = 0;window.startup={rows:[],origin:performance.timeOrigin};')
 patch('studio/realtime-player.mjs',b'this.ticks++;',b'this.ticks++; this.enter=this.clock.now();this.vsync=now;')
 patch('studio/realtime-player.mjs',b'this.onFrame?.(',b'''if(this.ticks<=420){
  const end=this.clock.now()
  startup.rows.push([this.vsync,this.enter,start,end,performance.memory.usedJSHeapSize])
  if(this.ticks===1){startup.first={wall:performance.timeOrigin+end,pose:value.slice(),program:document.querySelector('#openBook').getAttribute('aria-pressed')};'''+(b'''startup.png=document.querySelector('#figure').toDataURL()''' if pixels else b'')+b'''}}
  this.onFrame?.(''')
 return start
