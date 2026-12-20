// Optional developer test for the JS transport embedded in SKILL.md.
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {Script} from 'node:vm'

const markdown = readFileSync(new URL('../skills/handoff/SKILL.md', import.meta.url), 'utf8')
const script = new Script(markdown.split('```js')[1].split('```')[0])
const batch = '0123456789abcdef'
function part(i, body, total=4, id=batch) {
  const key = id+' '+i+'/'+total
  const s = '<<<H13 '+key+'>>>\n'+body+'\n<<<MID '+key+'>>>\n🚀\n<<<END '+key+'>>>'
  let hash = 0
  for (const ch of s) hash = (31*hash + ch.codePointAt(0)) >>> 0
  return [s,hash]
}

const parts = ['原需求','提议','撤销旧方案','最终决定'].map((s,i)=>part(i+1,s))
const [a,b,c,d] = parts
function send(input, total=4, cache=false) {
  const seen = []
  const memory = new Map()
  const context = {
    r:{output:JSON.stringify({batch,total,parts:input})},
    text:s=>seen.push(s), notify:cache ? undefined : s=>seen.push(s),
    store:(key,value)=>memory.set(key,value), load:key=>memory.get(key),
  }
  try {
    script.runInNewContext(context)
  } catch (error) {
    assert.equal(seen.length,0)
    throw error
  }
  if (cache) return Array.from(memory.get('h13:'+batch), row=>row[0])
  return seen
}
for (const cached of [true,false]) {
  assert.deepEqual(send([a,b,d,c],4,cached),parts.map(x=>x[0]))
  assert.deepEqual(send([d,c,b,a,c],4,cached),parts.map(x=>x[0]))
}
const ten = Array.from({length:10},(_,i)=>part(i+1,'正文',10))
assert.deepEqual(send([...ten].reverse(),10),ten.map(x=>x[0]))
assert.throws(()=>send([a,b,d,d]),/missing part/)
assert.throws(()=>send([a,b,c,d,part(3,'冲突')]),/conflicting part/)
assert.throws(()=>send([a,b,c,part(4,'正文',5)]),/invalid part/)
assert.throws(()=>send([a,b,c,part(4,'正文',4,'fedcba9876543210')]),/invalid part/)
assert.throws(()=>send([a,b,c,[d[0],-1]]),/invalid part/)
console.log('Transport checks passed')
