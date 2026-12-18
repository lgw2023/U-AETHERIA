// Self-contained playback data. A package cannot supply modules or paths.
const magic='AVATAR-STUDIO/1\n';
const limit=96*1024*1024;
function require(ok,why){if(!ok)throw Error(why)}
export function validatePackage(data){
 const {adapter,fps,base,revision,variant,rig,interaction}=data;
 require(adapter==='c03-stage-v1'&&fps===30,'此版本不支持该动作包');
 for(const [key,value] of Object.entries({base,revision})){
  require(/^[a-f0-9]{64}$/.test(value)&&value===variant[key],'模型版本不匹配');
 }
 require(typeof variant.name==='string'&&variant.name.length>0,'缺少版本名称');
 require(Array.isArray(interaction.touch)&&interaction.touch.every(v=>['front','left'].includes(v))&&
   Array.isArray(interaction.wave)&&interaction.wave.every(v=>v==='front')&&
   Number.isInteger(interaction.hitAlpha)&&interaction.hitAlpha>0&&interaction.hitAlpha<=255&&
   typeof interaction.resumeWalk==='boolean','互动绑定无效');
 require(rig.bank.in.length===43&&rig.bank.out.length===43&&rig.right.length===5&&
  rig.tracks.left&&rig.tracks.right&&rig.tracks.front&&rig.charts.left&&rig.charts.front,'动作素材不完整');
 const png=value=>require(typeof value==='string'&&value.startsWith('data:image/png;base64,iVBORw0KGgo'),'需要内嵌 PNG 素材');
 const ids=Object.keys(variant.textures);
 require(ids.length>0&&ids.every(k=>Object.hasOwn(rig.model.textures,k)),'部件未绑定');
 for(const layers of [rig.model.textures,rig.left,variant.textures,variant.views,rig.bank.in,rig.bank.out,rig.right])
  Object.values(layers).forEach(png);
 for(const group of [rig.link.arms,rig.link.legs])for(const p of Object.values(group.layers))png(p.url);
 return data;
}
export async function unpack(file){
 require(file.size<=limit,'角色包超出 96 MiB');
 const raw=new Uint8Array(await file.arrayBuffer());
 const decoder=new TextDecoder('utf-8',{fatal:true});
 const start=magic.length+65;
 const header=decoder.decode(raw.subarray(0,start));
 require(header.startsWith(magic)&&raw[start-1]===10,'不是可用的桌宠包');
 const body=raw.subarray(start);
 const hash=await crypto.subtle.digest('SHA-256',body);
 const hex=Array.from(new Uint8Array(hash),v=>v.toString(16).padStart(2,'0')).join('');
 require(header===magic+hex+'\n','桌宠包校验失败');
 return validatePackage(JSON.parse(decoder.decode(body)));
}
