// Short unattended smoke test using the normal display clock and pointer handler.
const $=id=>document.getElementById(id);
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const text=id=>$(id).textContent;
const until=async f=>{
 const start=performance.now();
 while(!f()){if(performance.now()-start>7000)throw Error('timeout: '+text('feedback'));await wait(30)}
};
const click=(x,y)=>{
 const r=$('after').getBoundingClientRect();
 $('after').dispatchEvent(new MouseEvent('click',{clientX:r.left+x*r.width,clientY:r.top+y*r.height}));
};
const start=performance.now();
const tray=() => window.petState().tray;
if(tray()!=='hidden')throw Error('initial controls');
window.petInput('menu');
$('more').click();
const expanded=$('tray').getBoundingClientRect();
if(tray()!=='expanded'||expanded.bottom>innerHeight)throw Error('expanded controls');
$('tray').querySelector('[data-action=wave]').click();
if(tray()!=='hidden')throw Error('action left controls up');
await until(()=>text('feedback').includes('招手'));
const wave=text('feedback');
$('reset').click();click(...window.petState().walkPoint);
await until(()=>text('direction')==='左侧'&&text('status')==='行走');
const canvas=$('after'),{width:w,height:h}=canvas;
const [fx,fy]=window.petState().focus;
const y=Math.floor(fy*h);
const strip=canvas.getContext('2d').getImageData(0,y,w,1).data;
let hit;
for(let x=0;x<w;x++)if(strip[x*4+3]>200&&
   (hit===undefined||Math.abs(x-fx*w)<Math.abs(hit-fx*w)))hit=x;
if(hit===undefined)throw Error('no opaque target');
window.petInput('tap',(hit+.5)/w,(y+.5)/h);
await until(()=>text('feedback').includes('续走'));
const touch=text('feedback');
await until(()=>text('status')==='行走'&&!text('feedback').includes('续走'));
const resumed=text('status');
$('reset').click();$('right').click();
await until(()=>text('direction')==='右侧');
$('front').click();await until(()=>text('direction')==='正面');
return {tray:tray(),bottom:expanded.bottom,wave,touch,resumed,returned:text('direction'),seconds:(performance.now()-start)/1000};
