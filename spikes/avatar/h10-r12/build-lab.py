"""Assemble a local file:// experiment. Only the in-memory copies get hooks."""
from pathlib import Path
import json,re,hashlib

root=Path(__file__).resolve().parent
def read(name):return (root/name).read_text()
def patch(text,before,after):
 if text.count(before)!=1:raise ValueError(before)
 return text.replace(before,after)
def module(name):
 text=read(name+'.mjs')
 if name in ('reader','turns'):
  digest=hashlib.sha256(text.encode()).hexdigest()
  if digest+'  '+name+'.mjs' not in read('logs/runtime.sha256').splitlines():
   raise ValueError('controller pin '+name)
 exports=re.findall(r'^export (?:async )?(?:function|const) (\w+)',text,re.M)
 text=re.sub(r"^import (\{[^}]+\}) from './([\w-]+).mjs'$",r"const \1=mods['\2']",text,flags=re.M)
 text=re.sub('^export ','',text,flags=re.M)
 return "mods['"+name+"']=(()=>{\n"+text+"\nreturn {"+','.join(exports)+"}})();\n"
def build():
 names='fields torso stance cloth binding reader attention company turns calibration timing schedule folio leaf-clock trial'.split()
 source='(()=>{\n"use strict";const mods={};\n'+''.join(map(module,names))
 data=json.loads(read('contacts.json'))['P02']
 contacts={k:data[k] for k in ['hands','covers']}
 layers={'items':[{k:x[k] for k in ('group','rect','name','uv')} for x in json.loads(read('rig/P02/layers.json'))['items']]}
 source+="globalThis.Lab={...mods.folio,...mods.schedule,...mods.trial,create:opts=>mods.trial.trial("+json.dumps(contacts)+","+json.dumps(layers)+",opts)};})();\n"
 (root/'lab-data.js').write_text(source)
if __name__=='__main__':build()
