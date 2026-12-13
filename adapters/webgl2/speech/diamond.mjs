// Procedural two-colour lips and a coordinate-coded cavity.
export function diamond({left=1,right=1,mirror=false,sx=1,sy=1}={}) {
    const w=12*sx,h=12*sy,n=w*h;
    const point=(x,y)=>[(mirror?11-x:x)*sx+(sx-1)/2,y*sy+(sy-1)/2];
    const rows=[],anchors=[];
    const rails=[1,3.25,5.75,8.25,10].map((x,i)=>{
        const dx=[0,-left,(right-left)/2,right,0][i];
        const up=i===2?4.25:6.25, low=i===2?7.75:6.25;
        const ys=[1,5.25,6.25,6.25,7.25,10], dest=[1,up-1,up,low,low+1,10];
        return ys.map((y,j)=>{
            const a=point(x,y), b=point(x+(j>0 && j<5?dx:0),dest[j]);
            if(i===0||i===4||j===0||j===5) anchors.push(a);
            return [...a,...b];
        });
    });
    for(let i=0;i<4;i++) for(let k=0;k<5;k++) {
        const a=rails[i],b=rails[i+1];
        for (const tri of [[a[k],b[k],b[k+1]],[a[k],b[k+1],a[k+1]]]) {
            if(new Set(tri.map(p=>p.join())).size!==3) continue;
            rows.push([k,...(mirror?tri.reverse():tri).flat()]);
        }
    }
    const mask=new Uint8Array(n).fill(1), oral=mask.slice(), seam=new Uint8Array(n), teeth=seam.slice();
    const rest=new Uint8Array(n*4),speech=rest.slice();
    for(let i=0;i<n;i++) {
        const x=(mirror?w-1-i%w:i%w)/sx,y=Math.floor(i/w)/sy;
        const upper=[197,43,56,255],lower=[239,118,98,255],skin=[223,172,129,255];
        rest.set(y<5||y>=8?skin:y<6?upper:lower,i*4);
        const extent=Math.max(0,1-Math.abs(x-5.75-(right-left)/2)*2/(5+left+right));
        const a=6.25-2*extent,b=6.25+1.5*extent;
        teeth[i]=Math.floor(x)===6 && Math.floor(y)===5 && sx===1 && sy===1 && !mirror && left===1 && right===1;
        speech.set(teeth[i]?[248,240,210,255]:y>a&&y<b?[10*x,8*y,38,255]:
                   y<a-1||y>b+1?skin:y<=a?upper:lower,i*4);
    }
    return {w,h,rows,anchors,curves:['smooth','linear','opening','linear','smooth'],
        minArea:.001,mask,oral,rest,speech,seam,teeth,neighbors:teeth[66]?[[66,55]]:[],turnover:.25,
        base:rest.slice(),work:rest.slice(),num:1,den:1};
}
