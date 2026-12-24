import {createRequire} from 'node:module'
import {readFileSync, writeFileSync} from 'node:fs'
import {join} from 'node:path'

const [vendors, job] = process.argv.slice(2)
const require = createRequire(join(vendors, 'zeikar-iki/package.json'))
const iki = require('./packages/mcp')
const ts = require('typescript')
const crop = {x:280, y:280, w:530, h:390}
const grid = await iki.viewIllustrationGrid({
  imagePath:join(job,'full/E02.png'), outputPath:join(job,'eye-grid.png'), crop, step:32, zoom:2
})
if (!grid.ok) throw Error(JSON.stringify(grid))
writeFileSync(join(job,'iki.json'),JSON.stringify(grid,null,2))
const source = readFileSync(join(vendors,'promptsoul/lib/server/motion-authoring.ts'),'utf8')
const compiled = ts.transpileModule(source,{compilerOptions:{
  target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext
}})
const {parseMotionSpec} = await import('data:text/javascript;base64,'+Buffer.from(compiled.outputText).toString('base64'))
const samples = [[0,1/3,2/3,1,0],[0,.30,1,.24,.48,.54,.78,0]]
const curves = samples.map((row,i)=>({control:'c0'+i,
  keyframes:row.map((value,j)=>({time:j/(row.length-1),value}))}))
const motion = parseMotionSpec(JSON.stringify({status:'ok',id:'promptsoul_ai_q',name:'Q avatar',duration:1,fade_in:.2,fade_out:.2,curves}))
console.log(JSON.stringify(motion.curves.map(c=>c.keyframes.map(k=>k.value))))
