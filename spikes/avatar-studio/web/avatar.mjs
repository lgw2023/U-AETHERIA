import {validateStage} from './c03-stage-package.mjs';
// Self-contained playback data. A package cannot supply modules or paths.
const magic='AVATAR-STUDIO/1\n';
const limit=96*1024*1024;
function require(ok,why){if(!ok)throw Error(why)}
const record=x=>x&&typeof x==='object'&&!Array.isArray(x);
const png=value=>require(typeof value==='string'&&value.startsWith('data:image/png;base64,iVBORw0KGgo'),'需要内嵌 PNG 素材');

function common({base,revision,variant,rig}){
 for(const [key,value] of Object.entries({base,revision})){
  require(typeof value==='string'&&/^[a-f0-9]{64}$/.test(value)&&value===variant[key],'模型版本不匹配');
 }
 require(typeof variant.name==='string'&&variant.name.length>0,'缺少版本名称');
 const {textures}=rig.model;
 require(record(textures)&&record(variant.textures),'缺少纹理');
 const ids=Object.keys(variant.textures);
 require(ids.length>0&&ids.every(k=>k&&Object.hasOwn(textures,k)),'部件未绑定');
 for(const group of [textures,variant.textures])Object.values(group).forEach(png);
}

function validatePose({base,revision,rig:{model},variant}){
 const {textures,geometry,recipe,bindings}=model;
 require(model.manifest===base&&model.recipeHash===revision,'姿态版本不匹配');
 const size=recipe.canvas.size;
 require(Array.isArray(size)&&size.length===2&&size.every(n=>Number.isSafeInteger(n)&&n>0),'画布无效');
 const ids=geometry.parts.map(p=>p.id);
 require(ids.length===Object.keys(textures).length&&new Set(ids).size===ids.length&&
   ids.every(id=>typeof id==='string'&&id&&Object.hasOwn(textures,id)),'图层未绑定');
 require(record(bindings)&&Object.values(bindings).every(b=>typeof b.parameter==='string'&&
    Object.hasOwn(recipe.parameters,b.parameter)),'参数未绑定');
 require(!variant.views,'不支持视角素材');
}

// Consumers can pin an adapter. An unknown name is never a generic fallback.
export function validatePackage(data,expected=data.adapter){
 require(data.adapter===expected,'动作包与播放器不匹配');
 const validate=new Map([['c03-stage-v1',validateStage],['pose-v1',validatePose]]).get(data.adapter);
 require(validate,'此版本不支持该动作包');
 common(data);
 validate(data,png);
 return data;
}
export async function unpack(file,expected){
 require(Number.isSafeInteger(file.size)&&file.size>=0&&file.size<=limit,'角色包超出 96 MiB');
 const raw=new Uint8Array(await file.arrayBuffer());
 require(raw.length===file.size&&raw.length<=limit,'角色包大小不匹配');
 const decoder=new TextDecoder('utf-8',{fatal:true});
 const start=magic.length+65;
 const header=decoder.decode(raw.subarray(0,start));
 require(header.startsWith(magic)&&raw[start-1]===10,'不是可用的桌宠包');
 const body=raw.subarray(start);
 const hash=await crypto.subtle.digest('SHA-256',body);
 const hex=Array.from(new Uint8Array(hash),v=>v.toString(16).padStart(2,'0')).join('');
 require(header===magic+hex+'\n','桌宠包校验失败');
 return validatePackage(JSON.parse(decoder.decode(body)),expected);
}
