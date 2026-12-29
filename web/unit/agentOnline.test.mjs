import assert from 'node:assert/strict'
import test from 'node:test'
import { decode, encode, firstStep, step, templates } from '../src/agentGraph.ts'
import { onlineIssue, onlineRequest, onlineResult } from '../src/agentOnline.ts'

const page = 'https://en.wikipedia.org/wiki/Apollo_11'
const source = {url:page, title:'Apollo 11', excerpt:'Mission overview', pageText:'full page body'}
const topic = 'Compare MLX and Core ML'
const privateFields = {skills:['vault/private'], source:'private notes', project:{name:'private work'}, file:{text:'private file'}}

test('online requests have a separate approval, isolated from workflow context and names', () => {
  for (const [mode, prompt] of [['page', page], ['search', 'Apollo 11']]) {
    const node=step('web','private title',' '+prompt+' ',{webMode:mode,...privateFields})
    const {review, request}=onlineRequest(node)
    assert.equal(review.kind, 'online')
    assert.equal(review.text, prompt)
    assert.equal(request.mode, 'chat')
    assert.deepEqual(request.web, {kind:mode,value:prompt})
    assert.doesNotMatch(JSON.stringify({request,review}), /private/)
    node.prompt = 'changed after approval'
    assert.equal(request.web.value, review.text)
  }
  const {request,review}=onlineRequest(step('research','private title',topic,privateFields))
  assert.equal(request.mode,'research')
  assert.deepEqual(request.research,{mode:'deep',topic,searches:2,pages:4})
  assert.match(review.text,/2 searches · 4 page reads/)
  assert.match(review.text,/Compare MLX and Core ML/)
  assert.doesNotMatch(JSON.stringify({request,review}), /private/)
})

test('only single public requests pass web validation', () => {
  for (const value of ['','http://example.org','https:///example.org','https://me:password@example.org',
    'https://@example.org','https://example.org:9000','https://127.1','https://[::1]',
    'https://192.168.10.2','https://site.local','https://localhost','https://example.org/\nprivate']) {
    assert.throws(()=>onlineRequest(step('web','Page',value,{webMode:'page'})), /HTTPS/, value)
  }
  for (const value of ['','pet\nfood','x'.repeat(301),page,'//example.org']) {
    assert.throws(()=>onlineRequest(step('web','Search',value)), /keywords/, value)
  }
  assert.equal(onlineIssue(step('web','Search','x'.repeat(300))),undefined)
  assert.equal(onlineIssue(step('web','Page',page+'?ref=top#history',{webMode:'page'})),undefined)
})

test('Deep Research enforces the public topic and the exact budget, including search-only runs', () => {
  for (const value of ['', 'ab', 'x'.repeat(401), 'Read '+page, 'www.example.org', 'ｈｔｔｐｓ：example.org','a\nb']) {
    assert.throws(()=>onlineRequest(step('research','Report',value)), /public topic/, value)
  }
  for (const params of [{searches:0},{searches:5},{pages:9},{pages:-1},{pages:0.1}]) {
    assert.throws(()=>onlineRequest(step('research','Report',topic,params)), /searches/)
  }
  const {request,review}=onlineRequest(step('research','Report',topic,{searches:1,pages:0}))
  assert.deepEqual(request.research,{mode:'deep',topic,searches:1,pages:0})
  assert.match(review.text,/1 search · 0 page reads/)
  assert.match(review.detail,/excerpts only/)
  assert.equal(onlineIssue(step('research','Report','x'.repeat(400),{searches:4,pages:8})),undefined)
})

test('saved configurations preserve the public fields without approvals or online history', () => {
  for (const kind of ['web','research']) {
    const {graph}=templates().find(t=>firstStep(t.graph)?.kind===kind)
    const online=firstStep(graph)
    const clean=encode(graph)
    Object.assign(online,{approved:true, sources:[source]})
    assert.equal(encode(graph),clean)
    const restore=wire=>decode(JSON.stringify(wire),['count_weekdays'])
    assert.equal(firstStep(restore(JSON.parse(clean))).approved,undefined)
    const invalid=kind==='web'?[{webMode:'other'},{searches:1}]:[{searches:'3'},{pages:9},{webMode:'search'}]
    for (const params of invalid) {
      const wire=JSON.parse(clean)
      Object.assign(firstStep(wire),params)
      assert.throws(()=>restore(wire),/invalid/)
    }
  }
})

test('results preserve citation numbers and evidence, without passing whole pages to later nodes', () => {
  const turn={answer:'A finding [1] and another [2].',sources:[
    {...source,read:true,writerExcerpt:'Exact lines'},
    {title:'Archive\nrecord',url:'https://example.org/2',excerpt:'Archive excerpt'}
  ],research:{searches:3,pages:2},usage:{searches:2,pages:1}}
  const {output,sources,message}=onlineResult(turn)
  assert.ok(output.includes('[1] Apollo 11 · Page read · '+page))
  assert.ok(output.includes('[2] Archive record · Search excerpt · https://example.org/2'))
  assert.match(output,/Search via Mwmbl/)
  assert.doesNotMatch(JSON.stringify({sources,output}), /full page body/)
  assert.equal(sources[0].excerpt,'Exact lines')
  assert.equal(sources[1].excerpt,'Archive excerpt')
  assert.equal(message,'2/3 searches · 1/2 page reads')
  assert.match(onlineResult({...turn,answer:'### Research limits\n\nMissing evidence'}).message,/Incomplete/)
  const single=onlineResult({web:{kind:'page'},answer:'A finding [1].',sources:[source]})
  assert.match(single.output,/Page read/)
  assert.doesNotMatch(single.output,/Search via Mwmbl/)
  assert.throws(()=>onlineResult({...turn,sources:[]}),/No sourced answer/)
  assert.throws(()=>onlineResult({...turn,answer:'  '}),/No sourced answer/)
  assert.throws(()=>onlineResult({...turn,sources:[{...source,url:'javascript:alert()'}]}),/public HTTPS/)
})
