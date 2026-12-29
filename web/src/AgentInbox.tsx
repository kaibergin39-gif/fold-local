import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { ArchiveIcon, ArrowClockwiseIcon, ArrowLeftIcon, CalendarDotsIcon, CheckIcon, CopyIcon,
  DownloadSimpleIcon, EnvelopeOpenIcon, MagnifyingGlassIcon, PauseIcon, PlayIcon, TrashIcon, TrayIcon } from '@phosphor-icons/react'
import { command, downloadText, hasSession } from './projectApi'
import { LockForm } from './Projects'
import { inbox, notifyInbox, type Detail, type Item, type Job, type Mailbox, type RequestScope } from './inboxApi'
import './agentInbox.css'

const FormattedReply=lazy(()=>import('./FormattedReply'))
const labels={done:'Completed',review:'Review draft',tool:'Tool permission',online:'Web permission',
  choice:'Choose a path',running:'Running',stopped:'Stopped',failed:'Failed'}
const waiting=(item:Item)=>['review','tool','online','choice'].includes(item.status)
const stamp=(time:number)=>new Date(time*1000).toLocaleString(undefined,{dateStyle:'medium',timeStyle:'short'})
const filters=['All','Needs you','Running','Completed','Archived'] as const
type Filter=typeof filters[number]
function matches(i:Item,filter:Filter) {
  if (i.archived) return filter==='Archived'
  return filter==='All'||(filter==='Needs you'&&waiting(i))||(filter==='Running'&&i.status==='running')||
    (filter==='Completed'&&i.status==='done')
}
type Actions={act:(op:string,id:string,response?:{revision:string;answer:string})=>void; busy:boolean}

export function PublicRequests({requests}:{requests:RequestScope[]}) {
  return <ul className="ibRequests">{requests.map(r=><li key={r.id}>
    <b>{r.kind==='research'?'Deep Research · '+r.searches+(r.searches===1?' search · ':' searches · ')+r.pages+(r.pages===1?' page read':' page reads'):
      r.kind==='page'?'Read one public page':'One public search'}</b>
    <div>{r.query}</div>
  </li>)}</ul>
}
function JobRow({job,act,busy,highlight}:{job:Job;highlight:boolean}&Actions) {
  const row=useRef<HTMLDivElement>(null)
  useEffect(()=>{if(highlight)row.current?.scrollIntoView({block:'nearest'})},[highlight])
  const [confirm,setConfirm]=useState<'pause'|'remove'>()
  const status=job.running?'Running':job.waiting?'Needs you':job.completed?'Finished':job.enabled?'Scheduled':'Paused'
  return <div ref={row} className="ibJob" aria-current={highlight||undefined}>
    <div className="ibRow"><strong>{job.name}</strong><span className={'ibTag'+(job.waiting?' wait':'')}>{status}</span></div>
    <p>{({daily:'Daily',weekly:'Weekly',once:'Once'})[job.repeat]} · {stamp(job.due)}
      {job.project && ' · '+job.project+(job.memory?' with memory':'')}</p>
    <details><summary>{job.steps.length} nodes · {job.online?'Approved web access':job.public.length?'Ask before going online':'Local only'}</summary>
      <p>{job.steps.join(' · ')}</p>
      <PublicRequests requests={job.public}/>
      {job.online && <p>These requests and limits apply every run, including manual reruns.</p>}
    </details>
    <div className="ibActions">
      {confirm?<><span>{confirm==='pause'?'Pause the schedule and discard the unfinished run?':'Remove this snapshot and discard unfinished runs?'}</span>
        <button onClick={()=>setConfirm(undefined)}>Cancel</button>
        <button className="ibDanger" disabled={busy} onClick={()=>{act(confirm,job.id);setConfirm(undefined)}}>
          {confirm==='pause'?'Pause and stop':'Remove schedule'}</button></>:<>
        <button disabled={busy||job.running||job.waiting} onClick={()=>act('run',job.id)}><PlayIcon size={14}/>Run now</button>
        {!job.completed && <button disabled={busy} onClick={()=>{
          if (job.enabled&&(job.running||job.waiting)) setConfirm('pause')
          else act(job.enabled?'pause':'enable',job.id)
        }}>
          {job.enabled?<><PauseIcon size={14}/>Pause</>:<>Resume</>}</button>}
        <button disabled={busy} onClick={()=>setConfirm('remove')}>Remove</button>
      </>}
    </div>
  </div>
}

function Content({item,act,busy,drafts}:{item:Detail;drafts:Map<string,string>}&Actions) {
  const [draft,setDraft]=useState(()=>drafts.get(item.revision)??item.text)
  const [copy,setCopy]=useState('')
  const [confirm,setConfirm]=useState(false)
  const respond=(answer:string)=>act('answer',item.id,{revision:item.revision,answer})
  const pending=waiting(item)
  const active=item.status==='running'||pending
  return <>
    <div className="ibRow"><h3>{item.name}</h3><span className={'ibTag '+(pending?'wait':item.status)}>{labels[item.status]}</span></div>
    <small>{stamp(item.updated)}</small>
    {item.detail && <p className="ibNotice" role="status">{item.detail}</p>}
    {item.trace.map((row,i)=>row.sources?.length?<details className="ibSources" key={i}>
      <summary>{row.title} · {row.sources.length===1?'1 source':row.sources.length+' sources'}</summary>
      {row.sources.map((link,index)=><a key={index} target="_blank" rel="noopener noreferrer nofollow"
        referrerPolicy="no-referrer" href={link.url}>[{index+1}] {link.title}<span>{new URL(link.url).hostname}</span></a>)}
    </details>:null)}
    {item.status==='review'?<textarea className="ibDraft" autoComplete="off" autoCorrect="off" spellCheck={false} aria-label="Review draft" value={draft} maxLength={150000}
      onChange={e=>{setDraft(e.target.value);drafts.set(item.revision,e.target.value)}}/>:item.text && (item.status==='done'?
      <div className="markdown"><Suspense fallback={<div className="ibText">{item.text}</div>}>
        <FormattedReply answer={item.text}/>
      </Suspense></div>:<div className="ibText">{item.text}</div>)}
    <div className="ibActions">
      {item.status==='review' && <button className="ibPrimary" disabled={busy||!draft.trim()} onClick={()=>respond(draft)}>
        <CheckIcon size={15}/>Approve and continue</button>}
      {item.status==='choice' && ['yes','no'].map(choice=><button key={choice} disabled={busy}
        onClick={()=>respond(choice)}>{choice==='yes'?'Yes':'No'}</button>)}
      {(item.status==='online'||item.status==='tool') &&
        <button className="ibPrimary" disabled={busy} onClick={()=>respond('approve')}>Allow once</button>}
      {active?<button disabled={busy} onClick={()=>act('stop',item.id)}>Stop run</button>:confirm?<><span>Delete this result?</span>
        <button onClick={()=>setConfirm(false)}>Cancel</button>
        <button disabled={busy} className="ibDanger" onClick={()=>act('delete',item.id)}>Delete result</button></>:<>
        {item.text && <>
          <button onClick={()=>void navigator.clipboard.writeText(item.text).then(()=>setCopy('Copied'),()=>setCopy('Copy failed'))}>
            <CopyIcon size={15}/>{copy||'Copy'}</button>
          <button aria-label="Download text" title="Download unencrypted text" onClick={()=>downloadText(item.text)}><DownloadSimpleIcon size={16}/></button>
        </>}
        {!item.read && <button disabled={busy} onClick={()=>act('read',item.id)}><EnvelopeOpenIcon size={15}/>Mark read</button>}
        <button disabled={busy} onClick={()=>act(item.archived?'restore':'archive',item.id)}>
          <ArchiveIcon size={15}/>{item.archived?'Restore':'Archive'}</button>
        <button aria-label="Delete result" disabled={busy} onClick={()=>setConfirm(true)}><TrashIcon size={16}/></button>
      </>}
    </div>
    {!!item.trace.length && <details className="ibHistory"><summary>Run history · {item.trace.length} {item.trace.length===1?'step':'steps'}</summary>
      {item.trace.map((row,i)=><div key={i}>
        <b>{i+1}. {row.title}</b><p>{row.message}</p>
        {row.evidence && <details><summary>Evidence</summary><div className="ibText">{row.evidence}</div></details>}
      </div>)}
    </details>}
  </>
}

function Mail({schedule}:{schedule?:string}) {
  const [data,setData]=useState<Mailbox>()
  // Review edits stay in this dialog only, and cannot apply to a new approval.
  const drafts=useRef(new Map<string,string>())
  const [detail,setDetail]=useState<Detail>()
  const [selected,select]=useState('')
  const [schedules,setSchedules]=useState(!!schedule)
  const [query,setQuery]=useState('')
  const [filter,setFilter]=useState<Filter>('All')
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  const [version,refresh]=useState(0)
  const latest=useRef<AbortController|null>(null)
  const reload=()=>refresh(n=>n+1)
  const items=data?.items.filter(i=>matches(i,filter))??[]
  const item=items.find(i=>i.id===selected)
  useEffect(()=>{
    const controller=new AbortController()
    latest.current=controller
    const {signal}=controller
    let timer:number
    async function load() {
      if (!document.hidden) {
        try {
          const result=await inbox<Mailbox>({op:'list',query},signal)
          if (!query) {
            const reviews=new Set(result.items.filter(i=>i.status==='review').map(i=>i.revision))
            for (const key of drafts.current.keys()) if (!reviews.has(key)) drafts.current.delete(key)
          }
          setData(result)
        } catch(e) {if (!signal.aborted) setError((e as Error).message)}
      }
      if (!signal.aborted) timer=window.setTimeout(load,3000)
    }
    timer=window.setTimeout(load,query?220:0)
    document.addEventListener('visibilitychange',reload)
    return ()=>{clearTimeout(timer);controller.abort();document.removeEventListener('visibilitychange',reload)}
  },[version,query])
  useEffect(()=>{
    if (!item || item.status==='running') {setDetail(undefined);return}
    const controller=new AbortController()
    void inbox<Detail>({op:'detail',id:item.id},controller.signal).then(setDetail).catch(e=>{
      if (!controller.signal.aborted) setError((e as Error).message)
    })
    return ()=>controller.abort()
  },[item?.id,item?.revision,item?.status,version])

  async function act(op:string,id:string,response?:{revision:string;answer:string}) {
    if (busy) return
    setBusy(true);setError('');latest.current?.abort()
    try {
      if (op==='background') await command({op,enabled:!data?.background})
      else await inbox({op,id,...response})
      if (response) drafts.current.delete(response.revision)
      if (op==='run' || op==='answer' || op==='stop') {
        setQuery('');setFilter('All');setSchedules(false)
        if (op==='run') select('')
        else setDetail(undefined)
      }
      if (op==='archive'||op==='restore'||op==='delete') select('')
      notifyInbox()
    } catch(e) {setError((e as Error).message)}
    finally {setBusy(false);reload()}
  }
  const full=item && (item.status==='running'?{...item,text:'',trace:[]}:
    detail?.id===item.id && detail.revision===item.revision?{...detail,...item}:undefined)
  return <div className="ibMail">
    <div className="ibTabs">
      <button aria-pressed={!schedules} onClick={()=>setSchedules(false)}><TrayIcon size={17}/>Inbox{data?.waiting?' ('+data.waiting+')':''}</button>
      <button aria-pressed={schedules} onClick={()=>setSchedules(true)}><CalendarDotsIcon size={17}/>Schedules</button>
      <button aria-label="Refresh Inbox" title="Refresh" disabled={busy} onClick={()=>{setError('');reload()}}><ArrowClockwiseIcon size={17}/></button>
    </div>
    {error && <p role="alert">{error}</p>}
    {!data?<p role="status">Opening encrypted Inbox…</p>:schedules?<div className="ibJobs">
      <div className="ibSettings">
        <label className="ibCheck"><input type="checkbox" checked={data.background} disabled={busy}
          onChange={()=>void act('background','')}/>Keep vault unlocked for background tasks</label>
        <p>Applies to all Fold schedules until you lock the vault or quit Fold. Otherwise the vault locks after 30 minutes of inactivity. Leave Fold running on an awake Mac.</p>
      </div>
      {!data.jobs.length && <p>Use Schedule in Agent mode to run a workflow now or later.</p>}
      {data.jobs.map(job=><JobRow key={job.id} highlight={schedule===job.id} {...{job,act,busy}}/>)}
    </div>:<div className={'ibSplit'+(item?' ibSelected':'')}>
      <div className="ibList">
        <label className="ibSearch"><MagnifyingGlassIcon size={17}/><input aria-label="Search Inbox" type="search" spellCheck={false} autoCorrect="off" autoComplete="off" maxLength={200}
          placeholder="Search runs and results" value={query} onChange={e=>{setQuery(e.target.value);select('')}}/></label>
        <select aria-label="Filter runs" value={filter} onChange={e=>{setFilter(e.target.value as Filter);select('')}}>
          {filters.map(f=><option key={f} value={f}>{f}{f==='Needs you'?' · '+data.waiting:f==='Running'?' · '+data.running:''}</option>)}
        </select>
        <div className="ibRows">
          {!items.length && <p>{filter==='All'&&!query?'No runs yet. Schedule a workflow in Agent mode to get started.':'No matching runs.'}</p>}
          {items.map(i=><button key={i.id} aria-pressed={i.id===selected} onClick={()=>{select(i.id);setError('')}}>
            <span className="ibRow"><b className="truncate">{i.name}</b>{!i.read && i.status!=='running' && <i aria-label="Unread"/>}</span>
            <span className="ibSnippet">{i.preview}</span>
            <span className="ibRow"><span className={'ibTag '+(waiting(i)?'wait':i.status)}>{labels[i.status]}</span>
              <time>{new Date(i.updated*1000).toLocaleString(undefined,{month:'short',day:'numeric',hour:'numeric',minute:'2-digit'})}</time></span>
          </button>)}
        </div>
      </div>
      <div className="ibDetail" key={item?.id+'-'+item?.revision}>
        {item?<><button className="ibBack" onClick={()=>select('')}><ArrowLeftIcon size={15}/>All runs</button>
          {full?<Content item={full} drafts={drafts.current} {...{act,busy}}/>:<p role="status">Opening run…</p>}</>:
          <div className="ibEmpty"><TrayIcon size={32}/><strong>{data.waiting?data.waiting+' awaiting your input':'Agent results'}</strong>
            <p>{items.length?'Choose a run to see its steps and results.':'Approvals and results appear here.'}</p></div>}
      </div>
    </div>}
  </div>
}

export default function AgentInbox({schedule}:{schedule?:string}) {
  const [open,setOpen]=useState(hasSession)
  const [exists,setExists]=useState<boolean>()
  const [error,setError]=useState('')
  useEffect(()=>{
    if (open) return
    const controller=new AbortController()
    void fetch('/api/projects/status',{signal:controller.signal}).then(r=>r.json()).then(data=>setExists(data.exists))
      .catch(()=>{if (!controller.signal.aborted) setError('Could not reach your vault. Check that Fold is running.')})
    return ()=>controller.abort()
  },[open])
  if (open) return <Mail schedule={schedule}/>
  return <div className="vault">
    <p>Agent Inbox keeps background runs, approvals and schedules in your encrypted project vault.</p>
    {exists===undefined?<p>{error||'Checking vault…'}</p>:<LockForm exists={exists} onOpen={()=>setOpen(true)}/>}
  </div>
}
