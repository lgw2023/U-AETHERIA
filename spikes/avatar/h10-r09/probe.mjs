import fs from 'node:fs'
import './lab-data.js'
import {solvePath,keys,add,sub,height,landmark,frame,paper,width,strips,limit} from './folio.mjs'
import {hit,segments,panels,paperTriangles} from './clearance.mjs'

const sim=Lab.create();sim.until(s=>s.active)
const book=sim.view().shape.book
const contact=JSON.parse(fs.readFileSync('contacts.json')).P02
const standard=frame(contact.covers,1)
const target=standard.project(paper(landmark).corner)
const touches={}
let min=Infinity,max=-Infinity
const lengths={}
let prior,previous
for(let n=0;n<=Math.round(keys.read*1000);n++){
 const u=n/1000
 const s=solvePath(u,book)
 const section=Object.keys(keys).filter(k=>keys[k]<=u).at(-1)
 const p=s.page
 const proxy=[...Object.values(segments(s)).flat(),...s.support]
 const sheet=[p.mid,...p.sides].flatMap(row=>row.flatMap(q=>[book.project(q),book.project(add(q,[0,height,0]))]))
 min=Math.min(min,...p.angles)
 max=Math.max(max,...p.angles)
 const v=[...sheet,...proxy].flat()
 if(prior){
  let d=0
  for(let i=0;i<v.length;i++)d=Math.max(d,Math.abs(v[i]-prior[i]))
  lengths[section]=(lengths[section]??0)+d
 }
 prior=v
 const surfaces={panel:panels(book),sheet:paperTriangles(s)}
 for(const [k,line] of Object.entries(segments(s))){
  for(const [key,tris] of Object.entries(surfaces)){
   if(tris.some(tri=>hit(tri,...line))){
    const r=touches[key+'-'+k]??=[]
    if(!r.length||r.at(-1)[1]+.0015<u)r.push([u,u])
    r.at(-1)[1]=u
   }
  }
 }
}
console.log(JSON.stringify({touches,lengths,minimum:Object.values(lengths).reduce((a,b)=>a+b)/150,min,max,target},null,1))
