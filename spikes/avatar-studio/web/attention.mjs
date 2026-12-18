// Unitless input, in screen coordinates. Time is supplied by the owning player.
function ramp(v) {
  const t=Math.min(1,Math.max(0,v));
  return t*t*(3-2*t);
}
const mix = (a,b,t) => a+(b-a)*t;
export class Attention {
  active = false;
  point(x, touch, pose) {
    if (!Number.isFinite(x) || Math.abs(x)>1 || typeof touch!=='boolean')
      throw RangeError('Invalid point');
    this.from = {...pose};
    this.x = x;
    this.touch = touch;
    this.age = 0;
    this.active = true;
  }
  advance(dt, base) {
    if (!Number.isFinite(dt) || dt<0) throw RangeError('Invalid clock');
    if (!this.active) return base;
    this.age += dt;
    const t = this.age;
    if (t>=1.8) {
      this.active = false;
      return base;
    }
    if (t===0) return {...this.from};
    const pulse = (a,b,c,d) => ramp((t-a)/(b-a))-ramp((t-c)/(d-c));
    const react = this.touch ? pulse(0,.15,.2,.48) : 0;
    const aim = {
      gaze:mix(this.from.gaze,this.x,ramp(t/.15)),
      head:mix(this.from.head,.86*this.x,ramp((t-.055)/.36))*(1-.38*react),
      breath:mix(this.from.breath,this.touch ? .82 : .28,ramp(t/.22)),
      blink:mix(this.from.blink,this.touch?1:0,ramp(t/.09))*(1-ramp((t-.125)/.16))
    };
    // With no lateral aim, acknowledge touch even on head-only bindings.
    if (this.touch) {
      const accent=(1-ramp(Math.abs(this.x)/.3))*pulse(.04,.30,.42,.82);
      aim.head=mix(aim.head,.58,accent);
    }
    for (const k in aim) aim[k]=mix(aim[k],base[k],ramp((t-1.08)/.72));
    return aim;
  }
}

// Object-fit: contain, with the stage centered in its CSS rectangle.
export function pick(rect,w,h,clientX,clientY,pixels) {
  const scale=Math.min(rect.width/w,rect.height/h);
  const u=(clientX-rect.left-(rect.width-scale*w)/2)/(scale*w);
  const v=(clientY-rect.top-(rect.height-scale*h)/2)/(scale*h);
  const inside=u>=0 && v>=0 && u<1 && v<1;
  const index=(h-1-Math.floor(v*h))*w+Math.floor(u*w);
  return {x:Math.max(-1,Math.min(1,2*u-1)),y:Math.max(0,Math.min(1,v)),
    touch:inside && pixels[4*index+3]>=128};
}
