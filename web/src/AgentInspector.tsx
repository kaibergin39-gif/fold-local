import { useEffect, useRef, useState } from 'react'
import { ArrowDownIcon, ArrowUpRightIcon, CheckIcon, CopyIcon, DownloadSimpleIcon, LockSimpleIcon, PaperclipIcon, TrashIcon, XIcon } from '@phosphor-icons/react'
import { canLink, firstStep, labels, path, ports, type Step, type Graph, type Port } from './agentGraph'
import { onlineIssue, onlineLabel, referenceLabel, type WebReference } from './agentOnline'
import { BrowserPicker } from './BrowserOptions'
import { type Inputs, type Pause, type Trace } from './agentRun'
import { type ProjectChoices } from './projectApi'
import { type Skill } from './skillApi'
import { AgentTool } from './AgentTool'
import { Glyph } from './AgentCanvas'
import { readDocument } from './client'
import { tools } from './connectorCatalog'

type Props={
  step:Step;graph:Graph;patch:(value:Partial<Step>)=>void;remove:()=>void;close:()=>void
  onBusy:(value:boolean)=>void;inputs:Inputs;change:(updates:Partial<Inputs>)=>void;projects?:ProjectChoices;unlock:()=>void
  draft:string;defaults:Skill[];link:(from:string,port:Port,to:string)=>void;visit:(id:string)=>void
}
function OnlineFields({step:s,patch}:Pick<Props,'step'|'patch'>) {
  const deep=s.kind==='research'
  const page=!deep && s.webMode==='page'
  const issue=onlineIssue(s)
  return <>
    {!deep && <label className="agField">Browse by
      <select value={s.webMode??'search'} onChange={e=>patch({webMode:e.target.value as Step['webMode'],prompt:'',browser:undefined,focus:undefined})}>
        <option value="search">Search the web</option><option value="page">Read a page</option>
      </select>
    </label>}
    <label className="agField">{deep?'Public topic':page?'Public HTTPS URL':'Public search'}
      <textarea className="agPublic" autoCorrect="off" autoComplete="off" spellCheck={false}
        maxLength={deep?400:page?4000:300} value={s.prompt} onChange={e=>patch({prompt:e.target.value})}
        placeholder={deep?'What should Fold investigate?':page?'https://…':'Enter keywords for Mwmbl…'}/>
    </label>
    {deep && <div className="agBudget">
      <label className="agField">Searches
        <select value={s.searches??2} onChange={e=>patch({searches:Number(e.target.value)})}>
          {[1,2,3,4].map(n=><option key={n}>{n}</option>)}
        </select>
      </label>
      <label className="agField">Page reads
        <select value={s.pages??4} onChange={e=>patch({pages:Number(e.target.value),browser:Number(e.target.value)<2?undefined:s.browser})}>
          {[0,1,2,3,4,5,6,7,8].map(n=><option key={n}>{n}</option>)}
        </select>
      </label>
    </div>}
    {(deep || page) && <BrowserPicker value={s} pages={deep?s.pages??4:undefined} change={patch}/>}
    {s.browser && <small>Run in the editor for one-time approval. Choose Text only to schedule this workflow.</small>}
    {s.prompt && issue && <small role="alert">{issue}</small>}
    <small>{deep?'Fold sends searches based on this topic to Mwmbl. '+(s.pages===0?'It uses search excerpts only.':'It reads selected pages within these limits.'):
      page?'Fold opens this address, including any query parameters.':'Fold sends these keywords to Mwmbl and uses search excerpts.'}</small>
    <small>The public request is saved with the workflow. Earlier steps stay on this Mac. Fold appends its cited answer to the incoming text.</small>
  </>
}

export function Inspector({step:s,graph,patch,remove,onBusy,inputs,change,projects,unlock,draft,defaults,close,link,visit}:Props) {
  const read=useRef<AbortController|null>(null)
  useEffect(()=>()=>{read.current?.abort();onBusy(false)},[])
  const [reading,setReading]=useState(false)
  const [issue,setIssue]=useState('')
  const writing=s.kind==='project'||s.kind==='write'
  const editPrompt=writing||s.kind==='decision'||s.kind==='review'
  const field=s.kind==='decision'?{ai:'Yes or no question',contains:'Phrase to match',above:'Threshold'}[s.rule]:
    s.kind==='review'?'Review instructions':s.kind==='project'?'Project question':'Instructions'
  const value=inputs.tools[s.id]
  const scope=inputs.project
  const first=firstStep(graph)
  return <>
    <div className="agHead"><Glyph kind={s.kind}/><h2>{labels[s.kind]}</h2><button className="icon" aria-label="Close settings" onClick={close}><XIcon/></button></div>
    <div className="agFields">
      <label className="agField">Node name<input value={s.title} maxLength={60} onChange={e=>patch({title:e.target.value})}/></label>
      {s.kind==='start' && <>
        <label className="agField">Input text
          <textarea className="agInput" disabled={reading} placeholder="Paste notes or attach a document…" maxLength={24000}
            value={inputs.source} onChange={e=>change({source:e.target.value})}/>
        </label>
        <div className="agLine">
          <label className="agAttach"><PaperclipIcon size={16}/> {reading?'Reading…':'Attach file'}
            <input type="file" accept=".pdf,.md,.txt,.docx,.csv" disabled={reading} onChange={async e=>{
              const file=e.target.files?.[0]
              e.target.value=''
              if (!file) return
              setReading(true);onBusy(true);setIssue('')
              read.current=new AbortController()
              const {signal}=read.current
              try {
                const doc=await readDocument(file,signal)
                if (!signal.aborted) change({source:doc.text})
              } catch(err){if (!signal.aborted) setIssue((err as Error).message)}
              finally {if (!signal.aborted) {setReading(false);onBusy(false)}}
            }}/>
          </label>
          {draft && <button className="agLink" disabled={reading} onClick={()=>change({source:draft})}>Use chat draft</button>}
          {inputs.source && <button className="agLink" disabled={reading} onClick={()=>change({source:''})}>Clear</button>}
        </div>
        {issue && <small role="alert">{issue}</small>}
        <small>Attaching a file replaces this text. Saved workflows leave out this input.</small>
        {(first?.kind==='web'||first?.kind==='research') && <small>These local notes are optional. Edit the public request in the next node.</small>}
      </>}
      {(s.kind==='web'||s.kind==='research') && <OnlineFields step={s} patch={patch}/>}
      {s.kind==='decision' && <label className="agField">Choose a path by
        <select value={s.rule} onChange={e=>patch({rule:e.target.value as Step['rule'],prompt:''})}>
          <option value="ai">AI decision with evidence</option>
          <option value="contains">Text contains</option>
          <option value="above">Number above</option>
        </select>
      </label>}
      {s.kind==='project' && <>
        {!projects?<button className="agSecondary" onClick={unlock}><LockSimpleIcon/>Unlock projects</button>:
          <label className="agField">Project for this run
            <select value={scope?.id||''} onChange={e=>{
              const item=projects.projects.find(p=>p.id===e.target.value)
              change({project:item?{id:item.id,name:item.name,memory:false}:undefined})
            }}><option value="">Choose a project…</option>
              {projects.projects.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </label>}
        {scope && <label className="agCheck"><input type="checkbox" checked={scope.memory}
          onChange={e=>change({project:{...scope,memory:e.target.checked}})}/>Include personal memory</label>}
        <small>{projects && !projects.projects.length?'Create a project in Projects first. ':''}All project nodes share these settings. Their answers pass to later steps.</small>
      </>}
      {editPrompt && <label className="agField">{field}
        <textarea maxLength={s.kind==='decision'?1000:4000} value={s.prompt} onChange={e=>patch({prompt:e.target.value})}
          placeholder={s.kind==='review'?'What should you check?':s.kind==='decision'?'Enter your rule…':'Describe the task for the local model…'}/>
      </label>}
      {s.kind==='decision' && <small>{s.rule==='ai'?'The model must quote the input. If unsure, Fold will ask you to choose a path.':
        s.rule==='above'?'Checks a single number, or the net change or weekday count from the preceding tool. Ambiguous values pause for review.':'Matches a literal phrase, ignoring case. The original text continues along the chosen path.'}</small>}
      {writing && <>
        <div className="agSkillList">
          <label className="agField">Skills · {s.skills.length} of 3
            <select aria-label="Add a skill" value="" disabled={s.skills.length>=3} onChange={e=>patch({skills:[...s.skills,e.target.value]})}>
              <option value="" disabled>Choose a skill…</option>
              {inputs.skills.filter(skill=>!s.skills.includes(skill.id)).map(skill=><option key={skill.id} value={skill.id}>{skill.name}</option>)}
            </select>
          </label>
          {s.skills.map(id=><button key={id} onClick={()=>patch({skills:s.skills.filter(selected=>selected!==id)})}>
            <span className="truncate">{inputs.skills.find(item=>item.id===id)?.name||'Missing skill'}</span><XIcon size={14}/></button>)}
          {!projects && s.kind==='write' && <button className="agLink" onClick={unlock}><LockSimpleIcon size={15}/>Unlock saved skills</button>}
          {!!defaults.length && <button className="agLink" onClick={()=>patch({skills:defaults.map(item=>item.id)})}>Use active chat skills</button>}
        </div>
        <small>{s.kind==='write'?'Uses the preceding output as reference material. ':''}Skills guide the local model for this step only.</small>
      </>}
      {s.kind==='specialist' && <>
        <label className="agField">Verified workflow
          <select value={s.mode} onChange={e=>patch({mode:e.target.value as Step['mode']})}>
            <option value="meeting">Meeting follow-up</option><option value="brief">Executive brief</option><option value="edit">Edit a draft</option>
          </select>
        </label>
        <small>Extract evidence, write a draft and check details. The workflow stops if the draft still fails after revision.</small>
      </>}
      {s.kind==='tool' && value && <>
        <AgentTool value={value} incoming={s.incoming} onBusy={onBusy} onSource={incoming=>{
          patch({incoming})
          change({tools:{...inputs.tools,[s.id]:{tool:s.tool}}})
        }} onChange={next=>{
          if (next.tool!==value.tool) patch({incoming:undefined,tool:next.tool,title:tools[next.tool].title})
          change({tools:{...inputs.tools,[s.id]:next}})
        }}/>
        <small>Fold asks before each tool call. {s.incoming?'The result replaces the incoming text.':'Results are appended to the incoming text.'} Choose fresh inputs each time you reopen the workflow.</small>
      </>}
      {s.kind==='output' && <p>Finish this path and show the final text for review. Scheduled runs deliver results to your Agent Inbox.</p>}
      {s.kind!=='output' && <div className="agRoutes"><h3>Connections</h3>
        {ports(s.kind).map(port=>{
          const to=path(graph,s.id,port)
          return <div key={port} className="agRoute"><label className="agField">{port==='next'?'Next node':port==='yes'?'If yes':'If no'}
            <select value={to||''} onChange={e=>link(s.id,port,e.target.value)}>
              <option value="">Disconnected</option>
              {graph.steps.filter(n=>canLink(graph,s.id,n.id)).map(n=><option key={n.id} value={n.id}>{n.title || labels[n.kind]}</option>)}
            </select>
          </label>
          <button disabled={!to} className="icon" onClick={()=>visit(to!)} aria-label={'Go to '+port+' node'}><ArrowDownIcon/></button></div>
        })}
      </div>}
      {s.kind!=='start' && <button className="agRemove" onClick={remove}><TrashIcon size={16}/>Remove node</button>}
    </div>
  </>
}

export function Permissions({graph,inputs}:{graph:Graph;inputs:Inputs}) {
  const needsProject=graph.steps.some(s=>s.kind==='project')
  const skillIds=new Set(graph.steps.flatMap(s=>s.skills))
  const used=inputs.skills.filter(item=>skillIds.has(item.id))
  const local=graph.steps.filter(s=>s.kind==='tool')
  const online=graph.steps.filter(s=>s.kind==='web'||s.kind==='research')
  return <div className="agPermissions">
    <h2>Review this run</h2>
    <p>Fold follows one path through up to {graph.steps.length} nodes, with a {online.some(s=>s.kind==='research')?30:10}-minute limit.
      {!online.length && ' Nothing is sent outside this Mac.'}</p>
    <b>Starting input</b><small>{inputs.source.trim().length.toLocaleString()} characters from the input node</small>
    {needsProject && <><b>Private context</b><small>{inputs.project?.name} · Memory {inputs.project?.memory?'on':'off'}</small></>}
    {used.length>0 && <><b>Selected skills</b><small>{used.map(s=>s.name).join(' · ')}</small></>}
    {local.length>0 && <><b>Local MCP tools</b><small>{local.map(s=>tools[s.tool].title).join(' · ')}</small><small>You’ll review the exact inputs before each call.</small></>}
    {online.length>0 && <><b>Public requests</b><small>Fold asks for separate approval at each online step. Earlier steps, files and project data stay on this Mac.</small>
      {online.map(s=><div key={s.id}><b>{onlineLabel(s)}</b><p>{s.prompt.trim()}</p>
        {s.focus && <p>Public goal · {s.focus.trim()}</p>}</div>)}</>}
    <details><summary>Review all nodes</summary>
      {graph.steps.map(s=><p key={s.id}><b>{s.title} · {labels[s.kind]}</b>{s.prompt || (s.kind==='start'?inputs.source:'')}</p>)}
    </details>
  </div>
}
function References({sources,name}:{sources:WebReference[];name?:string}) {
  return <details className="agReferences">
    <summary>{name && name+' · '}{sources.length} {sources.length===1?'source':'sources'}</summary>
    {sources.map((s,i)=><div key={i}>
      <a href={s.url} target="_blank" rel="noopener noreferrer nofollow">[{i+1}] {s.title||s.url} <ArrowUpRightIcon size={13}/></a>
      <small>{new URL(s.url).hostname} · {referenceLabel(s)}</small>
      {s.excerpt && <p>{s.excerpt}</p>}
    </div>)}
  </details>
}
export function Running({trace,graph,pending,resume,stop,output,active,error,edit,openDraft}:{
  trace:Trace[];graph:Graph;pending?:Pause;resume:(answer:string)=>void;stop:()=>void;output:string;active:boolean
  error:string;edit:()=>void;openDraft?:()=>void
}) {
  const [review,setReview]=useState<string>()
  const [copied,setCopied]=useState('')
  function download() {
    const link=document.createElement('a')
    link.href=URL.createObjectURL(new Blob([output],{type:'text/plain;charset=utf-8'}))
    link.download='Fold workflow.txt'
    link.click()
    setTimeout(()=>URL.revokeObjectURL(link.href),1000)
  }
  function answer(value:string) {setReview(undefined);resume(value)}
  const last=trace.at(-1)
  const online=graph.steps.find(s=>s.id===last?.id)
  const references=trace.map(row=>row.sources && <References key={row.id} sources={row.sources} name={graph.steps.find(s=>s.id===row.id)?.title}/>)
  return <>
    <div className="agHead"><h2 role="status">{pending?'Needs you':active?
      online?.kind==='web'||online?.kind==='research'?labels[online.kind]:'Running locally':output?'Output ready':'Run stopped'}</h2></div>
    <div className="agFields" key={pending?last?.id:output?'result':'active'}>
      {pending?<div className="agPending">
        <h3>{pending.title}</h3><p>{pending.detail}</p>
        {pending.kind==='review' && references}
        {pending.kind==='review'?<textarea className="agInput" aria-label="Review step output" value={review??pending.text} onChange={e=>setReview(e.target.value)}/>:
          <div className="agText">{pending.text}</div>}
        <div className="agLine">{pending.kind==='choice'?<>
          <button className="agPrimary" onClick={()=>answer('yes')}>Take Yes path</button>
          <button className="agSecondary" onClick={()=>answer('no')}>Take No path</button>
        </>:<button className="agPrimary" onClick={()=>answer(pending.kind==='online'?'allow':review??pending.text)} disabled={!(review??pending.text).trim()}>
          <CheckIcon size={16}/>{pending.kind==='review'?'Approve and continue':'Allow once'}</button>}</div>
      </div>:active && last?<p role="status">{last.message}</p>:null}
      {output && <>
        <div className="agText">{output}</div>
        {references}
        <div className="agLine">
          <button className="agSecondary" onClick={async()=>{
            try {await navigator.clipboard.writeText(output);setCopied('Copied')}
            catch {setCopied('Select the text to copy it.')}
          }}><CopyIcon size={16}/>Copy</button>
          <button className="agSecondary" title="Save an unencrypted text file" onClick={download}><DownloadSimpleIcon size={16}/>Download .txt</button>
        </div>
        {copied && <small role="status">{copied}</small>}
        {openDraft && <button className="agLink" onClick={openDraft}>Open in a new local draft <ArrowUpRightIcon size={15}/></button>}
        <small>Check the result before sharing. Downloads are unencrypted.</small>
      </>}
      {error && <p role="alert">{error}</p>}
      <h3>Run history</h3>
      <div className="agHistory">{trace.map(row=><details key={row.id}>
        <summary><b>{graph.steps.find(n=>n.id===row.id)?.title}</b><small>{row.message}</small></summary>
        {row.evidence && <><b>Evidence</b><div className="agText">{row.evidence}</div></>}
        {row.sources && <References sources={row.sources}/>}
        {row.output && <><b>Step output</b><div className="agText">{row.output}</div></>}
      </details>)}</div>
    </div>
    <div className="agFoot"><button className="agSecondary" onClick={active?stop:edit}>{active?'Stop run':'Back to editor'}</button></div>
  </>
}
