// Damped oscillators follow the pivot. Fixed step so seeking and export agree.
export const groups={front:[20,.48,1.22],sideHair:[15,.48,1.22],backHair:[12,.54,1],pendant:[17,.35,1.65]};
export const off={front:0,sideHair:0,backHair:0,pendant:0};
export const rate=120;
export class Swing{
  constructor(head=0){this.nodes=Object.keys(groups).map(()=>[head,0])}
  step(head){
    const result={};
    Object.entries(groups).forEach(([name,[freq,damping,gain]],i)=>{
      let [pos,v]=this.nodes[i];
      v+=((head-pos)*freq*freq-2*damping*freq*v)/rate;
      pos+=v/rate;
      this.nodes[i]=[pos,v];
      result[name]=Math.max(-1,Math.min(1,gain*(pos-head)));
    });
    return result;
  }
}
const clamp=x=>Math.min(1,Math.max(0,x));
const keys=[[0,0],[.38,0],[.96,.93],[1.92,.93],[2.30,-.76],[2.78,.86],[3.09,.86],[3.74,0],[4.18,0],[4.63,-.94],[5.18,-.94],[5.55,.68],[5.9,-.81],[6.44,-.81],[6.95,0],[8,0]];
export function tilt(t){
  for(let i=1;i<keys.length;i++){
    const [a,x]=keys[i-1],[b,y]=keys[i];
    if(t<=b){
      const u=clamp((t-a)/(b-a));return x+(y-x)*u*u*(3-2*u);
    }
  }
  return 0;
}
const solver=new Swing();
const samples=Array.from({length:961},(_,i)=>solver.step(tilt(i/rate)));
export function sway(t){
  const v=t*rate,i=Math.floor(v),out={};
  for(const name in groups)out[name]=samples[i][name]+(samples[Math.min(i+1,960)][name]-samples[i][name])*(v-i);
  return out;
}
