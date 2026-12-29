import { useEffect, useRef, useState } from 'react'
import { ArrowRightIcon, CalendarDotsIcon, CaretDownIcon, ChatCircleIcon, CheckIcon, ClockIcon, DownloadSimpleIcon,
  FileTextIcon, FolderPlusIcon, LockKeyIcon, MagnifyingGlassIcon, NotePencilIcon, PauseIcon,
  PlayIcon, PlusIcon, TrashIcon, UploadSimpleIcon, XIcon } from '@phosphor-icons/react'
import { ask, asText, command, downloadText, hasSession, lockVault, unlock, upload,
  type Answer, type ChatScope, type Entry, type Job, type Passage, type Project, type Snapshot } from './projectApi'
import { ReviewActions, SavedActions, type Review } from './Commitments'
import type { ActionItem } from './ActionItems'
import './projects.css'

export type WorkspaceTarget = {
  project:string
  item?:string
  schedule?:string
  add?:'file'|'schedule'
}

type Props = {
  initial:'library'|'schedule'|'save'
  workspaceTarget?:WorkspaceTarget
  chatText:string
  chatName:string
  chatScope?:ChatScope
  review?:Review
  onDraft?:(items:ActionItem[],project:{id:string;name:string})=>void
  insert:(text:string)=>void
  attach:(name:string,text:string)=>void
  chooseChat?:(scope:ChatScope)=>void
}
type Tab = 'library'|'schedule'|'ask'|'actions'
const memoryTypes = {fact:'Fact',style:'Writing preference',reference:'Reference only'}
type JobKind = keyof typeof jobs
const jobs = {reminder:'Reminder',ask:'Ask the project',meeting:'Meeting follow-up',brief:'Write a brief',edit:'Edit a draft'}
const date = (time:number)=>new Date(time*1000).toLocaleString(undefined,{dateStyle:'medium',timeStyle:'short'})
function nextHour() {
  const d=new Date(Date.now()+3600_000)
  return new Date(d.getTime()-d.getTimezoneOffset()*60_000).toISOString().slice(0,16)
}
const message=(err:unknown)=>err instanceof Error ? err.message : 'Check your connection to Fold.'
let selected=''
export function LockForm({exists,onOpen}:{exists:boolean;onOpen:(s:Snapshot)=>void}) {
  const [secret,setSecret]=useState('')
  const [repeat,setRepeat]=useState('')
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  return <form className="unlock" onSubmit={async e=>{
    e.preventDefault()
    if (!exists && repeat!==secret) {setError('The passphrases do not match.'); return}
    setBusy(true);setError('')
    try { onOpen(await unlock(secret,!exists)) }
    catch (err) {setError(message(err)); setBusy(false)}
  }}>
    <div className="vaultIntro"><LockKeyIcon size={28}/><div>
      <b>{exists?'Unlock your projects':'Create your private vault'}</b>
      <small>Keep files, personal notes, answers and schedules together on this Mac.</small>
    </div></div>
    <label>Vault passphrase<input type="password" autoComplete="off" minLength={12} maxLength={512} required
      placeholder={exists?'Enter your passphrase':'At least 12 characters'} value={secret} onChange={e=>setSecret(e.target.value)}/></label>
    {!exists && <><label>Confirm passphrase<input type="password" autoComplete="off" maxLength={512} required
      value={repeat} onChange={e=>setRepeat(e.target.value)}/></label>
      <small>Fold can’t recover this passphrase. Keep a copy somewhere safe. The encrypted vault locks after 30 minutes of inactivity.</small></>}
    {error && <p role="alert">{error}</p>}
    <button className="solid" disabled={busy || secret.length<12 || (!exists && !repeat)}>
      {busy?'Opening…':exists?'Unlock':'Create vault'}<ArrowRightIcon size={16}/></button>
  </form>
}

function Evidence({rows,open}:{rows:Passage[];open?:boolean}) {
  return <div className="evidence">{rows.map((s,i)=><details key={s.document+'-'+s.section} open={open}>
    <summary><span className="cite">[{i+1}]</span><b className="truncate">{s.name}</b>
      <span>Passage {s.section}</span><CaretDownIcon size={14}/></summary><p>{s.excerpt}</p>
  </details>)}</div>
}

function Result({a,insert,forget,attach}:{a:Answer;insert:(s:string)=>void;forget?:()=>void;attach?:Props['attach']}) {
  const ref=useRef<HTMLDivElement>(null)
  return <div className="vaultResult" ref={ref}>
    <div className="vaultLine"><b>{a.question}</b><button className="icon" aria-label="Download answer" title="Download unencrypted text"
      onClick={()=>downloadText(asText(a))}><DownloadSimpleIcon/></button>
      {forget && <button className="icon" aria-label="Delete answer" onClick={forget}><TrashIcon/></button>}</div>
    <small>{date(a.created)}</small>
    <p>{a.text.split(/(\[\d+\])/).map((part,i)=>{
      const n=Number(part.slice(1,-1))-1
      return i%2 && a.sources[n] ? <button className="cite" key={i} onClick={()=>{
        const el=ref.current?.querySelectorAll('details')[n]
        if (el) { el.open=true;el.scrollIntoView({block:'nearest'}) }
      }}>{part}</button>:part
    })}</p>
    <Evidence rows={a.sources}/>
    {a.text.length<=24000 && <button className="link" onClick={()=>insert(a.text)}>Use in chat <ArrowRightIcon size={15}/></button>}
    {attach && a.sources.length>0 && asText(a).length<=24000 &&
      <button className="link" onClick={()=>attach('Project answer and passages',asText(a))}>Attach with sources</button>}
  </div>
}

function ScheduleForm({save,busy}:{save:(v:object)=>void;busy:boolean}) {
  const [kind,setKind]=useState<JobKind>('reminder')
  const [name,setName]=useState('')
  const [text,setText]=useState('')
  const [due,setDue]=useState(nextHour)
  const [repeat,setRepeat]=useState('once')
  return <form className="vaultForm" onSubmit={e=>{e.preventDefault();save({name,text,kind,repeat,due:new Date(due).getTime()/1000})}}>
    <div className="pair"><label>Task name<input autoFocus value={name} onChange={e=>setName(e.target.value)} required maxLength={80}/></label>
      <label>Task type<select value={kind} onChange={e=>setKind(e.target.value as JobKind)}>
        {Object.entries(jobs).map(([v,k])=><option key={v} value={v}>{k}</option>)}</select></label></div>
    <label>{kind==='ask'?'Question for this project':kind==='reminder'?'Reminder text':'Source text for each run'}
      <textarea rows={3} value={text} onChange={e=>setText(e.target.value)} maxLength={kind==='ask'?1200:24000} required/></label>
    <div className="pair"><label>Next run on this Mac<input type="datetime-local" value={due} onChange={e=>setDue(e.target.value)} required/></label>
      <label>Repeat<select value={repeat} onChange={e=>setRepeat(e.target.value)}>
        <option value="once">Once</option><option value="daily">Daily</option><option value="weekly">Weekly</option></select></label></div>
    <small>Runs locally. Results appear here. No messages will be sent.</small>
    <button className="solid" disabled={busy || !text.trim() || !name.trim()}><CheckIcon/>Schedule task</button>
  </form>
}

function ScheduleRow({job,perform,insert,busy,reveal}:{job:Job;perform:(op:string)=>void;insert:(v:string)=>void;busy:boolean;reveal:boolean}) {
  const finished=job.completed
  const details=useRef<HTMLDetailsElement>(null)
  useEffect(()=>{
    if (!reveal || !details.current) return
    details.current.open=true
    details.current.querySelector('summary')?.focus()
    details.current.scrollIntoView({block:'center'})
  },[reveal])
  return <div className="vaultJob">
    <div className="vaultLine"><ClockIcon size={18}/><b>{job.name}</b>
      <button className="link" disabled={busy || job.running} onClick={()=>perform(job.failure?'retry':'run')}>{job.failure?'Retry':'Run now'}</button>
      {(!finished || job.running) && !(job.failure && !job.enabled && !job.running && job.repeat==='once') && <button className="icon" disabled={busy} aria-label={job.enabled||job.running?'Pause task':'Resume task'}
        title={job.enabled||job.running?'Pause and stop current run':'Resume, including one overdue run'}
        onClick={()=>perform(job.enabled||job.running?'pause':'resume')}>{job.enabled||job.running?<PauseIcon/>:<PlayIcon/>}</button>}
      <button className="icon" disabled={busy} aria-label="Delete task" onClick={()=>perform('unschedule')}><TrashIcon/></button>
    </div>
    <small>{jobs[job.kind as JobKind]} · {job.running?'Running…':job.failure&&!job.enabled?'Needs attention':finished?'Completed':job.enabled?date(job.due)+' · '+job.repeat:'Paused'}</small>
    {job.failure && !job.running && <p role="alert">Last attempt failed{job.failed_at?' · '+date(job.failed_at):''}. {job.failure}</p>}
    <details ref={details}><summary>Task and results ({job.results.length})</summary><p>{job.text}</p>
      {job.results.map(a=><Result key={a.id} a={a} insert={insert}/>)}</details>
  </div>
}

function SnapshotForm({project,chatText,chatName,chatScope,busy,cancel,save}:Pick<Props,'chatText'|'chatName'|'chatScope'> & {
  project:Project;busy:boolean;cancel:()=>void;save:(data:object)=>void
}) {
  const [accepted,setAccepted]=useState(false)
  const [name,setName]=useState(chatName.slice(0,120))
  const [note,setNote]=useState(chatText)
  if(!chatText) return <p className="emptyProject">There are no messages to save from this chat with the current project and memory setting.</p>
  if(chatScope && chatScope.id!==project.id && !accepted) return <div className="vaultConfirm">
    <b>This chat belongs to {chatScope.name}.</b>
    <p>Switch back to {chatScope.name}, or review a separate copy for {project.name}.</p>
    <button className="outline" type="button" onClick={()=>setAccepted(true)}>Review import</button>
  </div>
  return <form className="vaultForm" onSubmit={e=>{
    e.preventDefault();save({kind:'chat',text:note,name,requires_memory:!!chatScope?.memory})
  }}>
    <label>Title<input maxLength={120} value={name} onChange={e=>setName(e.target.value)} required/></label>
    <label>Chat snapshot<textarea rows={6} value={note} maxLength={300000} required
      onChange={e=>setNote(e.target.value)}/></label>
    <small>Review this copy for {project.name}. It includes matching messages and source links. Images and original attachments stay out.
      {chatScope?.memory?' This snapshot requires personal memory in chat.':''}</small>
    <div className="confirm"><button type="button" className="outline" onClick={cancel}>Cancel</button>
      <button disabled={busy||!note.trim()||!name.trim()||note.length>300000} className="solid">Save to project</button></div>
    {note.length>300000 && <small>Shorten the snapshot to 300,000 characters before saving.</small>}
  </form>
}

export function ProjectsPanel({initial,chatText,chatName,chatScope,review,onDraft,insert,attach,chooseChat,workspaceTarget}:Props) {
  const [data,setData]=useState<Snapshot>()
  const [exists,setExists]=useState<boolean>()
  const [target,setTarget]=useState(()=>!review && initial!=='save' && hasSession() ? workspaceTarget : undefined)
  const [id,setId]=useState(review?.project||target?.project||chatScope?.id||selected)
  const [staging,setStaging]=useState(!!review)
  const [tab,setTab]=useState<Tab>(review?'actions':initial==='schedule'||target?.schedule||target?.add==='schedule'?'schedule':'library')
  const [form,setForm]=useState<''|'note'|'name'|'schedule'|'save'>(initial==='save'?'save':'')
  const [newProject,setNewProject]=useState(false)
  const [label,setLabel]=useState('')
  const [name,setName]=useState('')
  const [note,setNote]=useState('')
  const [memoryType,setMemoryType]=useState<Entry['memory_type']>('fact')
  const [editing,setEditing]=useState('')
  const [memory,setMemory]=useState(chatScope?.memory??true)
  const [query,setQuery]=useState('')
  const [hits,setHits]=useState<{passages:Passage[];semantic?:boolean}>()
  const [view,setView]=useState<(Entry & {text:string})>()
  const [error,setError]=useState('')
  const [progress,setProgress]=useState('')
  const [remove,setRemove]=useState<{op:string;item:string;project:string}>()
  const pending=useRef<AbortController|null>(null)
  const picker=useRef<HTMLInputElement>(null)
  const project=data?.projects.find(p=>p.id===id) || data?.projects[0]
  const busy=!!progress
  const pid=project?.id
  function confirmRemoval(op:string,item='') {
    if(pid) setRemove({op,item,project:pid})
  }
  function fail(e:unknown) {
    if (!hasSession()) {setData(undefined);setView(undefined);setHits(undefined);setExists(true)}
    setError(message(e))
  }
  useEffect(()=>{
    async function init(){
      try {
        if (hasSession()) setData(await command({op:'list'}))
        else {
          const status=await fetch('/api/projects/status')
          if (!status.ok) throw new Error('Could not reach your vault.')
          setExists((await status.json()).exists)
        }
      } catch(e) {fail(e)}
    }
    function wipe(){
      pending.current?.abort()
      reset();setTarget(undefined);setStaging(false);setData(undefined);setExists(true);setId('');selected='';setMemory(true)
    }
    window.addEventListener('fold-vault-lock',wipe)
    void init()
    return ()=>{pending.current?.abort();window.removeEventListener('fold-vault-lock',wipe)}
  },[])
  useEffect(()=>{
    if (!data || busy) return
    let current=true
    const timer=setInterval(async ()=>{
      try {
        const s=await command({op:'list'})
        if (current) {
          if (pid && !s.projects.some(p=>p.id===pid)) {
            reset()
            selected=s.projects[0]?.id || ''
            setId(selected)
            setError('That project was removed in another tab.')
          } else if (view && !s.projects.find(p=>p.id===pid)?.items.some(i=>i.id===view.id)) {
            setView(undefined)
          }
          setData(s)
        }
      } catch(e) { if (current) fail(e) }
    },tab==='schedule'?3500:30000)
    return ()=>{current=false;clearInterval(timer)}
  },[data,tab,busy,pid,view])
  function reset(){
    setNewProject(false)
    setMemoryType('fact')
    setError('');setHits(undefined);setView(undefined);setRemove(undefined);setQuery('');setForm('');setLabel('');setName('');setNote('');setEditing('')
  }
  async function act(op:string, extra:object={}){
    setError('');setProgress('Saving…')
    try {
      const updated=await command({op,project:pid,...extra})
      setData(updated)
      if (op==='new' || op==='delete') {
        selected=updated.projects[0]?.id || ''
        setId(selected)
        if (op==='new' && form==='save') {setLabel('');setNewProject(false); return true}
      }
      if(op==='commitments') setStaging(false)
      if (['remove','add','new','delete','rename','schedule','edit'].includes(op)) reset()
      setRemove(undefined)
      return true
    } catch(e){fail(e);return false} finally{setProgress('')}
  }
  async function index(files:File[]){
    if (!pid||!files.length) return
    reset()
    const issues=[]
    try {
      for (const [i,file] of files.entries()) {
        setProgress('Indexing file '+(i+1)+' of '+files.length)
        try {setData(await upload(file,pid))}
        catch(e){issues.push(file.name+' — '+message(e)); if (!hasSession()) {fail(e);break}}
      }
    } finally {setProgress('');setError(issues.join('\n'))}
  }
  async function find(generate:boolean){
    if (!pid || !query.trim() || busy) return
    const controller=new AbortController()
    pending.current=controller
    setError('');setHits(undefined);setProgress('Searching this project…')
    try {
      if (generate) {
        await ask(pid,query,controller.signal,(msg,rows)=>{setProgress(msg);if(rows) setHits({passages:rows})})
        setData(await command({op:'list'}));setHits(undefined);setQuery('')
      } else {
        const result=await command<{passages:Passage[];semantic:boolean}>({op:'search',project:pid,text:query})
        setHits(result)
      }
    } catch(e){if(!controller.signal.aborted)fail(e)}
    finally{pending.current=null;setProgress('')}
  }
  async function read(item:string){
    setError('');setProgress('Opening…')
    try {setView(await command<Entry & {text:string}>({op:'read',project:pid,item}))}
    catch(e){fail(e)}finally{setProgress('')}
  }
  // Resolve the workspace link once, against fresh metadata. Never open a
  // detail or start a form on the fallback project after a deletion.
  useEffect(()=>{
    if (!data || !target) return
    setTarget(undefined)
    if (!project || target.project!==project.id) {
      setError('That project is no longer available.')
    } else if (target.item) {
      const item=project.items.find(row=>row.id===target.item && row.kind!=='memory')
      if (!item) setError('That item is no longer available.')
      else if (item.requires_memory && !memory) setError('Enable personal memory to open this saved chat from the workspace.')
      else void read(item.id)
    } else if (target.schedule && !project.schedules.some(job=>job.id===target.schedule)) {
      setError('That task is no longer available.')
    } else if (target.add==='schedule') {
      setForm('schedule')
    }
  },[data,target,project,memory])
  const alert=error && <p role="alert">{error}</p>
  if (!data) return <div className="vault">{alert}{exists===undefined ? !error && <p>Opening projects…</p>:
    <LockForm exists={exists} onOpen={s=>{setData(s);setError('')}}/>}</div>
  const lock=async()=>{
    pending.current?.abort()
    setData(undefined);setExists(true);reset();selected=''
    try {await lockVault()} catch(e){fail(e)}
  }
  const create=!project || newProject
  const openActions=project?.commitments?.filter(item=>!item.completed).length||0
  const failures=project?.schedules.filter(job=>job.failure).length||0
  const latestRun=project?.schedules.flatMap(job=>job.results).sort((a,b)=>b.created-a.created)[0]
  const onlyReferences=!!project?.items.length && project.items.every(item=>item.kind==='memory'&&item.memory_type==='reference')
  const needsMemory=!!project?.items.length && project.items.every(item=>item.kind==='memory'||item.requires_memory)
  return <div className="vault">
    <div className="vaultLine">
      {project?<select aria-label="Choose project" disabled={busy} value={pid} onChange={e=>{
        selected=e.target.value;setId(selected)
        if(form==='save'){setRemove(undefined);setError('');setNewProject(false);setLabel('')}else reset()
      }}>
        {data.projects.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select>:<b>Private vault</b>}
      {project && <button className="icon" title="New project" aria-label="New project" disabled={busy} onClick={()=>{
        if(form!=='save')reset()
        setNewProject(true)
      }}><FolderPlusIcon/></button>}
      <button className="outline" onClick={lock}><LockKeyIcon size={16}/>Lock</button>
    </div>
    {project && !create && <div role="tablist" className="vaultTabs">
      {(['library','ask','actions','schedule'] as Tab[]).map(t=><button key={t} role="tab" disabled={busy} aria-selected={tab===t}
        onClick={()=>{reset();setTab(t)}}>{{library:'Library',ask:'Ask project',actions:'Actions',schedule:'Schedules'}[t]}</button>)}
    </div>}
    {alert}
    {busy && <div role="status" className="vaultLine"><b>{progress}</b>{pending.current && <button className="link"
        onClick={()=>pending.current?.abort()}>Stop</button>}</div>}
    {remove && <div className="vaultConfirm">
      <b>{{delete:'Delete this project and all its data?',remove:'Delete this item and answers with its excerpts?',
        forget:'Delete this answer?',unschedule:'Delete this task and its results?'}[remove.op]}</b>
      <div className="confirm"><button className="outline" onClick={()=>setRemove(undefined)}>Cancel</button>
        <button className="danger" disabled={busy||pid!==remove.project} onClick={()=>void act(remove.op,{project:remove.project,item:remove.item})}>Delete</button></div>
    </div>}
    {create || form==='name' ? <form className="vaultForm" onSubmit={e=>{
      e.preventDefault();void act(create?'new':'rename',{name:label})
    }}>
      {!project && <p>Create a project to index files, remember details and run tasks. Each project has its own set of sources.</p>}
      <label>Project name<input value={label} required maxLength={80} onChange={e=>setLabel(e.target.value)} placeholder="e.g. Studio planning"/></label>
      <div className="confirm">{project && <button className="outline" type="button" onClick={reset}>Cancel</button>}
        <button className="solid" disabled={busy||!label.trim()}>{create?'Create project':'Save name'}</button></div>
    </form>:tab==='library' ? <>
      {view ? <div className="vaultDetail"><div className="vaultLine"><b>{view.name}</b>
        <button className="icon" title="Download unencrypted text" aria-label="Download text" onClick={()=>downloadText(view.text)}><DownloadSimpleIcon/></button>
        <button className="icon" aria-label="Back to library" onClick={()=>setView(undefined)}><XIcon/></button></div>
        <p>{view.text}</p>
        {view.kind==='memory' && <button className="link" onClick={()=>{
          setEditing(view.id);setName(view.name);setNote(view.text);setMemoryType(view.memory_type??'fact');setView(undefined);setForm('note')
        }}>Edit memory</button>}
        {view.text.length<=24000 ? <>
          <button className="link" onClick={()=>attach(view.name,view.text)}>Attach to chat</button>
          <button className="link" onClick={()=>insert(view.text)}>Use in chat <ArrowRightIcon size={15}/></button>
          <small>A copy stays in this tab after you lock the vault. Clear the session to remove it.</small>
        </>:<small>Use Ask project to find passages in long documents.</small>}</div>
      :form==='save'? <SnapshotForm key={[pid,chatScope?.id,chatScope?.memory,!!chatText].join('|')} project={project}
          chatText={chatText} chatName={chatName} chatScope={chatScope} busy={busy} cancel={reset} save={values=>void act('add',values)}/>
      :form==='note'? <form className="vaultForm" onSubmit={e=>{
          e.preventDefault();void act(editing?'edit':'add',{kind:'memory',text:note,name,item:editing,memory_type:memoryType})
        }}>
          <label>Title<input maxLength={120} value={name} onChange={e=>setName(e.target.value)} required/></label>
          <label>Memory type<select value={memoryType} onChange={e=>setMemoryType(e.target.value as Entry['memory_type'])}>
            {Object.entries(memoryTypes).map(([v,label])=><option key={v} value={v}>{label}</option>)}
          </select></label>
          <label>Personal memory<textarea rows={6} value={note} maxLength={300000}
            required onChange={e=>setNote(e.target.value)} placeholder="Add a fact or preference to recall in this project."/></label>
          <small>{{fact:'Fold can use this note for relevant questions when personal memory is on.',
            style:'Fold can apply this preference to writing tasks when personal memory is on.',
            reference:'Only Find passages in Ask project can retrieve this note. Chat, generated answers and schedules skip it.'}[memoryType]}
            {editing && ' Updating this memory removes saved answers that cite its previous text.'}</small>
          <div className="confirm"><button type="button" className="outline" onClick={reset}>Cancel</button>
            <button disabled={busy||!note.trim()||!name.trim()} className="solid">Save to project</button></div>
        </form> : <>
          {(openActions>0||failures>0||latestRun) && <div className="projectSummary">
            {openActions>0 && <button className="link" onClick={()=>setTab('actions')}>Open actions · {openActions}</button>}
            {failures>0 && <button className="link risk" onClick={()=>setTab('schedule')}>Failed runs · {failures}</button>}
            {latestRun && <button className="link" onClick={()=>setTab('schedule')}>Latest result · {date(latestRun.created)}</button>}
          </div>}
          {chooseChat && <div className="vaultChat">
            <button className="link" disabled={busy || onlyReferences || (!memory && needsMemory)}
              onClick={()=>chooseChat({id:project.id,name:project.name,memory})}>
              <ChatCircleIcon size={18}/>Use project in chat<ArrowRightIcon size={15}/>
            </button>
            <label>Personal memory<button type="button" className="switch" role="switch" aria-label="Personal memory"
              aria-checked={memory} onClick={()=>setMemory(!memory)}><span/></button></label>
            <small>{!project.items.length ? 'Start a chat now or add files and notes for Fold to use.'
              : onlyReferences ? 'Use Find passages in Ask project for reference notes. Add a file or another memory type to use chat.'
              : !memory && needsMemory
              ? 'Turn on memory or add files to use this project in chat.'
              : 'Fold uses relevant passages from this project. Replies stay in this tab after you lock the vault.'}</small>
          </div>}
          <div className="vaultTools"><input ref={picker} type="file" hidden multiple accept=".txt,.md,.csv,.pdf,.docx"
            onChange={e=>{void index(Array.from(e.target.files||[]));e.target.value=''}}/>
            <button className="solid" autoFocus={target?.add==='file' && target.project===pid} disabled={busy}
              onClick={()=>picker.current?.click()}><UploadSimpleIcon/>Add files</button>
            <button className="outline" disabled={busy} onClick={()=>setForm('note')}><NotePencilIcon size={16}/>Add memory</button>
            {chatText && <button className="outline" disabled={busy} onClick={()=>setForm('save')}>Save chat</button>}
          </div>
          <small>TXT, MD, CSV, PDF or DOCX · 5 MiB and 300,000 characters per file. Fold indexes extracted text.</small>
          {project.items.length===0 ? <p className="emptyProject">Add a document or a note. Ask project will show the passages behind each answer.</p>:
            <div className="vaultEntries">{project.items.map(item=><div key={item.id} className="vaultLine">
              <button disabled={busy} className="entry" onClick={()=>void read(item.id)}>
                {item.kind==='memory'?<NotePencilIcon/>:<FileTextIcon/>}
                <span className="truncate">{item.name}<small>{item.kind==='memory'?memoryTypes[item.memory_type]||'Fact':item.kind==='chat'?'Chat':'Document'} · {item.size.toLocaleString()} characters{item.requires_memory?' · Memory required':''}</small></span>
              </button><button className="icon" disabled={busy} aria-label={'Delete '+item.name}
                onClick={()=>confirmRemoval('remove',item.id)}><TrashIcon size={16}/></button>
            </div>)}</div>}
          <div className="vaultTools"><button className="link" onClick={()=>{setForm('name');setLabel(project.name)}}>Rename project</button>
            <button className="link risk" onClick={()=>confirmRemoval('delete')}>Delete project</button></div>
        </>}
    </>:tab==='actions' ? staging && review ?
      <ReviewActions key={pid} project={project} review={review} busy={busy} act={act} onDraft={onDraft}/> :
      <SavedActions key={pid} project={project} busy={busy} act={act} onDraft={onDraft}/>
    :tab==='ask'?<>
      <form className="vaultForm" onSubmit={e=>{e.preventDefault();void find(true)}}>
        <label>Question for {project.name}<textarea value={query} rows={2} maxLength={1200} required disabled={busy}
          onChange={e=>setQuery(e.target.value)} placeholder="What changed in the launch plan?"/></label>
        <div className="vaultTools">
          <button className="solid" disabled={busy||!query.trim()}><ArrowRightIcon/>Ask project</button>
          <button type="button" className="outline" disabled={busy||!query.trim()} onClick={()=>void find(false)}><MagnifyingGlassIcon size={16}/>Find passages</button>
        </div>
        <small>{hits?.semantic===false ? 'Semantic search is unavailable. Fold searched by keyword.' :
          'Fold searches this project by meaning and keywords.'} The latest 30 answers stay here. Find passages runs without saving your search.</small>
      </form>
      {hits && (hits.passages.length?<Evidence rows={hits.passages} open/>:<p>No matching passages.</p>)}
      {project.answers.map(a=><Result key={a.id} a={a} insert={insert} attach={attach} forget={()=>confirmRemoval('forget',a.id)}/>)}
    </>:<>
      <div className="vaultLine"><b>{project.schedules.length} scheduled {project.schedules.length===1?'task':'tasks'}</b>
        <button className="solid" disabled={busy} onClick={()=>setForm(form==='schedule'?'':'schedule')}>
          {form==='schedule'?'Cancel':<><PlusIcon/>New task</>}</button></div>
      {form==='schedule' && <ScheduleForm save={values=>void act('schedule',values)} busy={busy}/>}
      {project.schedules.map(job=><ScheduleRow key={job.id} job={job} insert={insert} busy={busy}
        reveal={target?.project===project.id && target.schedule===job.id}
        perform={op=>op==='unschedule'?confirmRemoval(op,job.id):void act(op,{item:job.id})}/>)}
      <div className="vaultBackground"><label><input type="checkbox" checked={data.background} disabled={busy}
        onChange={e=>void act('background',{enabled:e.target.checked})}/> Keep vault unlocked for background tasks</label>
        <small>Applies to all projects until you lock or stop Fold, even after closing the tab. Otherwise the vault locks after 30 idle minutes.</small>
        <small><CalendarDotsIcon size={14}/> Tasks run while this Mac is awake and Fold is running with the vault unlocked. One missed run catches up on return. The latest five results stay here.</small>
      </div>
    </>}
  </div>
}
