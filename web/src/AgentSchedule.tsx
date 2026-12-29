import { useState } from 'react'
import { ArrowRightIcon, CalendarPlusIcon, CheckCircleIcon, GlobeIcon, LockSimpleIcon } from '@phosphor-icons/react'
import { encode, labels, type Graph } from './agentGraph'
import type { Inputs } from './agentRun'
import { inbox, notifyInbox, type RequestScope } from './inboxApi'
import { PublicRequests } from './AgentInbox'
import './agentInbox.css'

function later() {
  const date=new Date(Date.now()+3600000)
  return new Date(date.getTime()-date.getTimezoneOffset()*60000).toISOString().slice(0,16)
}
type Props={name:string; graph:Graph; inputs:Inputs; writing:boolean; setWriting:(value:boolean)=>void; open:()=>void}
export function AgentSchedule({name,graph,inputs,writing,setWriting,open}:Props) {
  const [title,setTitle]=useState(name)
  const [when,setWhen]=useState('now')
  const [date,setDate]=useState(later)
  const [grant,setGrant]=useState(false)
  const [error,setError]=useState('')
  const [saved,setSaved]=useState(false)
  const project=graph.steps.some(s=>s.kind==='project')?inputs.project:undefined
  const tools=graph.steps.filter(s=>s.kind==='tool')
  const requests:RequestScope[]=graph.steps.filter(s=>s.kind==='web'||s.kind==='research').map(s=>({
    id:s.id,kind:s.kind==='research'?'research':s.webMode??'search',query:s.prompt.trim(),
    searches:s.kind==='research'?s.searches??2:0,pages:s.kind==='research'?s.pages??4:0,
  }))
  const now=when==='now'
  async function submit() {
    if (writing || saved) return
    const due=now?0:new Date(date).getTime()/1000
    if (!now && (!due || due<=Date.now()/1000)) {setError('Choose a future date and time.');return}
    setWriting(true);setError('')
    try {
      await inbox({op:'create',name:title.trim(),graph:encode(graph),source:inputs.source,
        tools:Object.fromEntries(tools.map(s=>{
          const value=inputs.tools[s.id]
          return [s.id,s.incoming?s.tool==='find_passages'?{phrase:value.fields?.phrase.trim()}:{}:value.call]
        })),project:project?.id??'',memory:!!project?.memory,due,repeat:now?'once':when,
        approved:true,grants:grant?requests:[]})
      notifyInbox()
      setSaved(true)
    } catch (e) {setError((e as Error).message)}
    finally {setWriting(false)}
  }
  if (saved) return <div className="ibSchedule">
    <strong><CheckCircleIcon/>{now?'Sent to Agent Inbox':'Schedule saved'}</strong>
    <p>Find results, review requests and the saved snapshot in Agent Inbox. You can close the editor.</p>
    <div className="agFoot"><button className="agPrimary" onClick={open}>Open Agent Inbox<ArrowRightIcon size={15}/></button></div>
  </div>
  return <div className="ibSchedule">
    <label className="agField">Workflow name<input disabled={writing} autoComplete="off" spellCheck={false} maxLength={80} value={title} onChange={e=>setTitle(e.target.value)}/></label>
    <div className="ibTime">
      <label className="agField">Run<select disabled={writing} value={when} onChange={e=>setWhen(e.target.value)}>
        <option value="now">Now in background</option><option value="once">Once later</option>
        <option value="daily">Daily</option><option value="weekly">Weekly</option>
      </select></label>
      {!now && <label className="agField">First run · local time<input disabled={writing} type="datetime-local" value={date} onChange={e=>setDate(e.target.value)}/></label>}
    </div>
    <section>
      <strong><LockSimpleIcon size={16}/>Encrypted snapshot</strong>
      <p>Fold saves these {graph.steps.length} nodes, their instructions, library skill references, input ({inputs.source.length.toLocaleString()} characters) and any tool arguments or file text in your vault. Template edits won’t change this run.</p>
      {project && <p>Uses current sources in <b>{project.name}</b>{project.memory?' including personal memory':' without personal memory'}.</p>}
      <p>Human reviews, uncertain choices and local tool calls wait for you in Agent Inbox.</p>
      <details>
        <summary>Review saved inputs and steps</summary>
        <div className="ibText">{graph.steps.map(step=>{
          const tool=inputs.tools[step.id]
          const instructions=step.kind==='tool'?(step.incoming?'Previous step · '+(tool.fields?.phrase||step.tool):
            JSON.stringify(tool.call,null,2)):step.kind==='start'?inputs.source:step.prompt
          const skills=step.skills.map(id=>inputs.skills.find(s=>s.id===id)?.name)
          return [step.title+' · '+labels[step.kind],instructions,skills.join(', ')].filter(Boolean).join('\n')
        }).join('\n\n')}</div>
      </details>
    </section>
    {!!requests.length && <section>
      <strong><GlobeIcon size={16}/>Public requests</strong>
      <PublicRequests requests={requests}/>
      <p>Only these public requests can go online. Research plans searches locally from the topic. Searches use Mwmbl. Reads may follow redirects and failed attempts count.</p>
      <label className="ibCheck"><input disabled={writing} type="checkbox" checked={grant} onChange={e=>setGrant(e.target.checked)}/>Allow these requests and limits on every run, including manual reruns</label>
      {!grant && <p>Fold will ask in Agent Inbox before each online step.</p>}
    </section>}
    <p>Keep Fold running and your vault unlocked. Manage auto-lock in Agent Inbox → Schedules. After sleep or a lock, missed repeats run once.</p>
    {error && <p role="alert">{error}</p>}
    <div className="agFoot"><button className="agPrimary" disabled={!title.trim()||writing} onClick={()=>void submit()}>
      <CalendarPlusIcon size={16}/>{writing?'Saving…':now?'Run in background':'Schedule workflow'}</button></div>
  </div>
}
