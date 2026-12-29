import { useEffect, useId, useRef, useState } from 'react'
import { ArrowUpRightIcon, CalendarDotsIcon, ChatCircleIcon, FileTextIcon, FlowArrowIcon,
  TrayIcon, TreeStructureIcon, PlusIcon, EnvelopeSimpleIcon, ListChecksIcon, PaperclipIcon, type Icon } from '@phosphor-icons/react'
import { sameScope, title, type Chat } from './client'
import { command, hasSession, type ChatScope, type Entry, type Job } from './projectApi'
import type { WorkspaceTarget } from './Projects'
import { actionPrompt } from './prompts'

type WorkspaceIndex = {
  id:string
  items:Omit<Entry,'memory_type'>[]
  schedules:Pick<Job,'id'|'name'|'due'|'enabled'|'completed'|'running'>[]
  agents:{id:string;name:string;enabled:boolean}[]
}

// Keep the home page out of document text, agent graphs and past answers.
// A different project, a lock, or a late response must never populate this view.
export function useWorkspaceIndex(project?:string, covered=false) {
  const [data,setData]=useState<WorkspaceIndex>()
  const [error,setError]=useState('')
  const [version,refresh]=useState(0)
  useEffect(()=>{
    if (!project || !hasSession() || covered) {setData(undefined);setError('');return}
    let current=true
    const invalidate=()=>{current=false;setData(undefined);refresh(n=>n+1)}
    const change=(e:Event)=>{
      if ((e as CustomEvent).detail?.id===project) invalidate()
    }
    const reload=()=>refresh(n=>n+1)
    window.addEventListener('fold-vault-lock',invalidate)
    window.addEventListener('fold-project-change',change)
    window.addEventListener('fold-inbox-change',reload)
    window.addEventListener('focus',reload)
    setError('')
    void command<WorkspaceIndex>({op:'workspace',project}).then(result=>{
      if (!current) return
      if (result.id!==project || !Array.isArray(result.items)) throw new Error('Reopen Projects to refresh this workspace.')
      setData(result)
    }).catch(err=>{if(current){setData(undefined);setError(err.message)}})
    return ()=>{
      current=false
      window.removeEventListener('fold-vault-lock',invalidate)
      window.removeEventListener('fold-project-change',change)
      window.removeEventListener('fold-inbox-change',reload)
      window.removeEventListener('focus',reload)
    }
  },[project,covered,version])
  return {data:project && data?.id===project ? data : undefined,error:project?error:'',retry:()=>refresh(n=>n+1)}
}

const sections=['Chats','Files','Workflows']
function when(ms:number) {
  const d=new Date(ms)
  if (d.toDateString()===new Date().toDateString()) return 'Today'
  return d.toLocaleDateString(undefined,{day:'numeric',month:'short',...(d.getFullYear()!==new Date().getFullYear()?{year:'numeric'}:{})})
}
type Action = {key:string; icon:Icon; label:string; note:string; click:()=>void}
type HomeProps = {
  project?:ChatScope
  chats:Chat[]
  active:string
  index:ReturnType<typeof useWorkspaceIndex>
  choose:(chat:string,turn?:string)=>void
  manage:(target:WorkspaceTarget)=>void
  open:(panel:'agent'|'workflows'|'inbox'|'schedules',schedule?:string)=>void
  compose:()=>void
  insert:(prompt:string)=>void
  pick:()=>void
  disabled:boolean
}

export function WorkspaceTabs({project,chats,active,index,choose,manage,open,compose,insert,pick,disabled}:HomeProps){
  const [tab,setTab]=useState(0)
  const [all,showAll]=useState(false)
  const id=useId()
  const tabs=useRef<HTMLDivElement>(null)
  const {data,error}=index
  const rows:Action[]=[]
  const scope=project?.id
  // Saved snapshots are read-only entries. Live chats remain in this tab.
  // Mixed histories and detached drafts are accessible through the rail's Chats
  // menu, but their titles and files don't belong to any one workspace.
  const scoped=chats.filter(c=>!c.privateDraft && c.project?.id===scope &&
    c.project?.memory===project?.memory && c.turns.every(t=>sameScope(t,project)))
  const stored=data?.items.filter(entry=>!entry.requires_memory || project?.memory) || []
  const add=tab===0 ? compose : tab===1 ? (scope?()=>manage({project:scope,add:'file'}):pick)
    : (scope?()=>manage({project:scope,add:'schedule'}):()=>open('agent'))
  const plus=scope?['New project chat','Add project files','Schedule task']:['Start workspace chat','Attach a file','Build a workflow']
  if(tab===0){
    for(const c of scoped) {
      if(c.id===active)continue
      rows.push({key:c.id,icon:ChatCircleIcon,label:title(c),note:c.turns.length?(c.updated?when(c.updated):'This tab'):'Draft',click:()=>choose(c.id)})
    }
  }
  if(tab!==2 && scope){
    for(const item of stored.filter(item=>item.kind===(tab===0?'chat':'file'))){
      rows.push({key:item.id,icon:tab===0?ChatCircleIcon:FileTextIcon,label:item.name,
        note:(tab===0?'Saved · ':'')+when(item.added*1000),click:()=>manage({project:scope,item:item.id})})
    }
  }else if(tab===1){
    for(const c of scoped){
      if(c.file)rows.push({key:c.id,icon:PaperclipIcon,label:c.file.name,note:'Open draft',click:()=>{change(0);choose(c.id)}})
      for(const t of [...c.turns].reverse()){
        if(t.file&&!t.project&&!t.privateHistory)rows.push({key:t.id,icon:FileTextIcon,label:t.file.name,note:'Open chat',click:()=>choose(c.id,t.id)})
      }
    }
  }else if(tab===2){
    if(scope && data){
      for(const job of data.schedules){
        rows.push({key:job.id,icon:CalendarDotsIcon,label:job.name,
          note:job.running?'Running':job.completed?'Completed':job.enabled?when(job.due*1000):'Paused',
          click:()=>manage({project:scope,schedule:job.id})})
      }
      for(const job of data.agents)rows.push({key:job.id,icon:TreeStructureIcon,label:job.name,note:job.enabled?'Agent · Active':'Agent · Inactive',click:()=>open('inbox',job.id)})
    }
    rows.push({key:'workflows',icon:FlowArrowIcon,label:'Guided workflows',note:'Meeting, brief or edit',click:()=>open('workflows')},
      {key:'agent',icon:TreeStructureIcon,label:'Agent editor',note:'Build a workflow',click:()=>open('agent')},
      {key:'inbox',icon:TrayIcon,label:'Agent Inbox',note:'Reviews and runs',click:()=>open('inbox')})
  }
  const starter=tab===0 && !rows.length && (!scope||!!data)
  if(starter)rows.push(
    {key:'compose',icon:EnvelopeSimpleIcon,label:'Draft a follow-up email',note:'Prompt',click:()=>insert('Draft a concise follow-up email about ')},
    {key:'summarize',icon:FileTextIcon,label:'Summarize a document',note:'Attach file',click:pick},
    {key:'notes',icon:ListChecksIcon,label:'Turn notes into action items',note:'Prompt',click:()=>insert(actionPrompt.prompt)})
  function change(n:number){setTab(n);showAll(false)}
  return <section className="homeItems" aria-label="Workspace">
    <div className="itemHeader">
      <div ref={tabs} role="tablist" aria-label="Workspace views">
        {sections.map((label,i)=><button key={label} role="tab" id={id+i} aria-controls={id+'-panel'}
          aria-selected={tab===i} tabIndex={tab===i?0:-1} onClick={()=>change(i)}
          onKeyDown={e=>{
            const n=({Home:0,End:2,ArrowRight:(i+1)%3,ArrowLeft:(i+2)%3} as Record<string,number>)[e.key]
            if(n===undefined)return
            e.preventDefault();change(n);tabs.current?.querySelectorAll('button')[n].focus()
          }}>{label}</button>)}
      </div>
      <button className="icon" title={plus[tab]} aria-label={plus[tab]} disabled={disabled&&tab===1} onClick={add}><PlusIcon size={18}/></button>
    </div>
    <div className="workspaceList" id={id+'-panel'} role="tabpanel" aria-labelledby={id+tab}>
      {scope&&!data&&(error?<div className="itemsEmpty" role="alert">{error}<button onClick={index.retry}>Retry</button></div>
        :<div className="itemsEmpty" role="status">Opening workspace…</div>)}
      {(all?rows:rows.slice(0,3)).map(({key,icon:Glyph,label,note,click})=>
        <button key={key} className="workspaceRow" aria-label={label} title={label} disabled={disabled&&key==='summarize'} onClick={click}>
          <Glyph size={18}/><span className="truncate">{label}</span><small>{note}</small><ArrowUpRightIcon size={14}/>
        </button>)}
      {rows.length>3&&<button className="showMore" onClick={()=>showAll(!all)}>{all?'Show fewer':'Show all '+rows.length}</button>}
      {tab===1&&!rows.length&&(!scope||!!data)&&<div className="itemsEmpty">
        <span>{scope?'No files in this project.':'Attachments from chats in this tab appear here.'}</span>
        <button onClick={add} disabled={disabled}>{scope?'Add files':'Attach a document'}</button>
      </div>}
    </div>
  </section>
}
