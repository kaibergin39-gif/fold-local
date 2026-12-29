import test from 'node:test'
import assert from 'node:assert/strict'
import {setImmediate as tick} from 'node:timers/promises'
import {step} from '../src/agentGraph.ts'
import {
  activityLock, activityUnlock, chatUsage, getLog, intentFor, logged, manageLog, track, trackAgent,
} from '../src/activityLog.ts'

const secret='PRIVATE_CONTENT'
const privateTurn={mode:'chat',prompt:'Summarise '+secret,answer:secret,skills:[{name:secret,body:secret}],
  project:{id:secret,name:secret,memory:true},file:{name:secret,text:secret},error:secret}
const token='only-in-header'
const auth={headers:()=>({'x-fold-session':token}),expire:()=>activityLock()}

test('estimated task types never copy input text or identifying data',()=>{
  assert.equal(intentFor('What is a project?'),'question')
  assert.equal(intentFor('Compare vendors'),'compare')
  assert.equal(intentFor('Draft a newsletter'),'draft')
  assert.equal(intentFor('Analyse the data'),'analyze')
  assert.equal(intentFor(secret),'')
  assert.deepEqual(chatUsage(privateTurn,true),{action:'chat',attachment:true,project:true,
    memory:true,skills:1,think:true,intent:'summarize',approval:''})
  assert.equal(chatUsage({...privateTurn,web:{kind:'page',value:secret}},false).action,'web_page')
  assert.equal(chatUsage({...privateTurn,mode:'research',research:{mode:'deep',topic:secret}},false).action,'deep')
})

test('in-memory log is bounded and ignores old tasks after pause, clear or lock',async t=>{
  t.mock.method(globalThis,'fetch',()=>{throw new Error('unexpected network')})
  assert.equal(getLog().mode,'session')
  await assert.rejects(manageLog({op:'mode',mode:'vault'}), /Unlock/)
  for (let i=0;i<510;i++) track({action:'chat'})('completed')
  assert.equal(getLog().tab.length,500)
  const late=track({action:'image'})
  await manageLog({op:'clear'})
  late('completed')
  await manageLog({op:'mode',mode:'paused'})
  const skipped=track({action:'voice'})
  track({action:'project'})('failed')
  await manageLog({op:'mode',mode:'session'})
  skipped('completed')
  assert.deepEqual(getLog().tab,[])
  const previous=track({action:'memory'})
  track({action:'memory'})('completed')
  activityLock()
  previous('completed')
  assert.deepEqual(getLog().tab,[])
  assert.equal(fetch.mock.callCount(),0)
})

test('agent path includes visited steps only, once, and counts only finished tools',()=>{
  const steps=[step('start',secret),step('tool',secret),step('project',secret,'Rewrite '+secret,{skills:[secret]}),
    step('review',secret),step('tool',secret),step('web',secret)]
  const trace=trackAgent({steps,links:[]},true)
  for (const [i,s] of steps.slice(0,5).entries()) {
    for (const status of i===4?['running','error']:['running','running','done','done']) {
      trace.step({id:s.id,status,output:secret,message:secret})
    }
  }
  trace.finish('stopped')
  trace.finish('completed')
  assert.equal(getLog().tab.length,1)
  const [row]=getLog().tab
  assert.deepEqual(row.kinds,['start','tool','project','review','tool'])
  assert.deepEqual(row.tools,['count_weekdays'])
  assert.equal(row.project,true)
  assert.equal(row.memory,true)
  assert.equal(row.skills,1)
  assert.equal(row.intent,'rewrite')
  assert.equal(row.status,'stopped')
  assert.doesNotMatch(JSON.stringify(row),/PRIVATE_CONTENT/)
  activityLock()
})

test('logs outcome without arguments, result or error messages',async()=>{
  const usage={action:'mcp',tools:['count_weekdays'],approval:'once'}
  assert.equal(await logged(usage,async()=>secret),secret)
  await logged({...usage,approval:'deny'},async()=>secret)
  await assert.rejects(logged(usage,async()=>{throw new Error(secret)}))
  await assert.rejects(logged(usage,async()=>{throw new Error(secret)},AbortSignal.abort()))
  await logged(undefined,async()=>secret)
  assert.deepEqual(getLog().tab.map(x=>x.status),['stopped','failed','stopped','completed'])
  assert.doesNotMatch(JSON.stringify(getLog()),/PRIVATE_CONTENT/)
  activityLock()
})

test('encrypted metadata is opt-in, authenticated and content-free. A stale write never reappears',async t=>{
  activityUnlock(auth,'vault',7)
  const requests=[]
  t.mock.method(globalThis,'fetch',async(path,init)=>{
    assert.equal(path,'/api/activity')
    assert.equal(init.headers['x-fold-session'],token)
    assert.doesNotMatch(init.body,/PRIVATE_CONTENT|only-in-header/)
    const body=JSON.parse(init.body)
    requests.push(body)
    if (body.op==='list') return Response.json({mode:'paused',revision:8,entries:[]})
    return Response.json({}, {status:requests.length===1?200:409})
  })
  const usage=chatUsage(privateTurn,true)
  track(usage)('completed')
  await tick()
  assert.equal(getLog().tab.length,0)
  assert.deepEqual(requests[0],{op:'record',revision:7,event:{...usage,status:'completed',seconds:requests[0].event.seconds}})
  track(usage)('failed')
  await tick()
  assert.equal(getLog().mode,'paused')
  assert.equal(getLog().tab.length,0)
  assert.equal(requests.length,3)
  activityLock()
})

test('expired sessions never leak vault data into the tab, disk failures keep a tab copy',async t=>{
  activityUnlock(auth,'vault',1)
  const mock=t.mock.method(globalThis,'fetch',async()=>Response.json({}, {status:503}))
  track(chatUsage(privateTurn,false))('completed')
  await tick()
  assert.match(getLog().warning,/tab/)
  assert.equal(getLog().tab.length,1)
  mock.mock.mockImplementation(async()=>Response.json({}, {status:401}))
  track(chatUsage(privateTurn,false))('completed')
  await tick()
  assert.equal(getLog().unlocked,false)
  assert.equal(getLog().tab.length,0)
})

test('search combines local dates, action, status, tool names, node path, labels and intent',async()=>{
  const {describeActivity,searchActivity}=await import('../src/activityLog.ts')
  const labels={start:'Input',tool:'Local tool',research:'Deep Research'}
  const tools={compare_sheets:{title:'Compare sheets'}}
  const entries=[
    {created:new Date(2026,1,1,0,1)/1000,status:'completed',action:'background',kinds:['start','tool','research'],
      tools:['compare_sheets'],approval:'scheduled',label:'Quarterly planning'},
    {created:new Date(2026,0,31,23,59)/1000,status:'failed',action:'chat',intent:'draft',skills:2,memory:true},
  ].map(row=>describeActivity(row,labels,tools))
  const search=(search,filters={})=>searchActivity(entries,{search,...filters}).map(x=>x.row.action)
  assert.deepEqual(search('SHEETS Quarterly research scheduled web'),['background'])
  assert.deepEqual(search('local failed DRAFT memory'),['chat'])
  assert.deepEqual(search('planning',{status:'failed'}),[])
  assert.deepEqual(search('',{from:'2026-02-01'}),['background'])
  assert.deepEqual(search('',{to:'2026-01-31'}),['chat'])
  assert.deepEqual(search('',{action:'background',status:'completed',from:'2026-02-01',to:'2026-02-01'}),['background'])
})

test('finished public nodes count actual use once and exclude source details',()=>{
  const steps=[step('research',secret,'Compare '+secret,{searches:4,pages:8}),step('web',secret,secret)]
  const trace=trackAgent({steps,links:[]})
  for (const [i,s] of steps.entries()) {
    const row={id:s.id,status:'done',sources:[{url:secret}],usage:i===0?{searches:2,pages:3}:{searches:0,pages:1}}
    trace.step(row)
    trace.step(row)
  }
  trace.finish('completed')
  const [row]=getLog().tab
  assert.equal(row.searches,2)
  assert.equal(row.pages,4)
  assert.equal(row.intent,'compare')
  assert.doesNotMatch(JSON.stringify(row),/PRIVATE_CONTENT/)
  activityLock()
})

test('task titles require encrypted opt-in and only use the safe manual first line',async t=>{
  const calls=[]
  t.mock.method(globalThis,'fetch',async(path,init)=>{
    calls.push(JSON.parse(init.body))
    return Response.json({})
  })
  const title='Compare Apollo 11 and 13'
  const manual=title+'\n'+secret
  track({action:'chat'},manual)('completed')
  assert.doesNotMatch(JSON.stringify(getLog()),/Apollo|PRIVATE_CONTENT/)
  activityUnlock(auth,'vault',1)
  track({action:'chat'},manual)('completed')
  assert.equal(calls.at(-1).title,undefined)
  activityUnlock(auth,'vault',2,true)
  track({action:'chat'},manual)('completed')
  assert.equal(calls.at(-1).title,title)
  assert.equal(calls.at(-1).event.title,undefined)
  assert.equal(calls.at(-1).event.label,undefined)
  track({action:'deep'},'Review the Apollo missions.  ')('completed')
  assert.equal(calls.at(-1).title,'Review the Apollo missions')
  track({action:'chat'},'Weekly update '.repeat(12))('completed')
  assert.equal(calls.at(-1).title.length,80)
  for (const text of ['https://example.org','user@corp.net','Password abc','report.pdf',
                      'API key here','A nice meeting '+ 'recap '.repeat(20)+'https://example.org']) {
    track({action:'chat'},text)('completed')
    assert.equal(calls.at(-1).title,undefined)
  }
  track({action:'mcp'},title)('completed')
  assert.equal(calls.at(-1).title,undefined)
  trackAgent({steps:[],links:[]},false,'Weekly   report').finish('completed')
  assert.equal(calls.at(-1).title,'Weekly report')
  assert.doesNotMatch(JSON.stringify(calls),/PRIVATE_CONTENT/)
  await tick()
  activityLock()
  assert.equal(getLog().titles,false)
})
