import test from 'node:test';
import assert from 'node:assert/strict';
import {presenceTrack} from '../web/presence-track.mjs';

const head={parameter:'turn',limits:[-8,4],checked:[0,.4],direction:-1};
const breath={parameter:'chest',limits:[-.5,1],checked:[0,0],direction:1};
test('static and unverified controls submit once and stay neutral',()=>{
 for(const profile of [{},{breath}]){
   const track=presenceTrack(profile);
   assert.equal(track.length,481);
   assert.equal(track.at(-1).updates,1);
   assert(track.every(r=>!Object.keys(r.held).length));
 }
});
test('checked direction, partial saturation, opt-in research and exact return',()=>{
 for(const research of [false,true]){
   const track=presenceTrack({head,breath},research);
   assert.deepEqual(track,presenceTrack({head,breath},research));
   assert(track[160].held.turn>0);
   if(!research)assert.equal(track[160].held.turn,.4);
   assert(track.every(({held})=>research||(!held.chest&&(held.turn??0)>=0&&(held.turn??0)<=.4)));
   assert.equal(track.some(({held})=>held.turn<0),research);
   assert.equal(track.some(({held})=>held.chest),research);
   assert.equal(Object.keys(track.at(-1).held).length,0);
   assert(track.at(-1).updates<240);
 }
});
test('reject ambiguous parameters and checked bounds beyond the original range',()=>{
 assert.throws(()=>presenceTrack({head,breath:head}));
 assert.throws(()=>presenceTrack({head:{...head,checked:[0,5]}}));
});
test('a rapid gaze reversal never stalls behind the breathing clock',()=>{
 const gaze={parameter:'x',limits:[-1,1],checked:[-1,1],direction:1};
 const track=presenceTrack({gaze});
 for(const {reference,held} of track)assert(Math.abs((reference.x??0)-(held.x??0))<=.052);
 assert(track[155].held.x<-.7&&track[260].held.x>.7);
});
test('the return to neutral bounds held breathing error during fast fades',()=>{
 const track=presenceTrack({breath:{...breath,limits:[-1,1],checked:[-1,1]}});
 for(const {reference,held} of track)assert(Math.abs((reference.chest??0)-(held.chest??0))<=.07);
});
