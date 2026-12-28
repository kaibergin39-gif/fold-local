import { useState } from 'react'
import { AlarmIcon, CheckIcon, NotePencilIcon, TrashIcon } from '@phosphor-icons/react'
import type { ActionItem } from './ActionItems'
import type { Project } from './projectApi'

export type Review = {items:(ActionItem & {slot?:number})[]; title:string; revision:string; project?:string}
export type Commitment = ActionItem & {
  id:string; slot:number; title:string; revision:string; version:number; saved:number
}
type Props = {
  project:Project
  busy:boolean
  act:(op:string,fields:object)=>Promise<boolean>
  onDraft?:(items:ActionItem[],project:{id:string;name:string})=>void
}
type Fields = Omit<ActionItem, 'source'>
const when=(seconds:number)=>new Date(seconds*1000).toLocaleString(undefined,{dateStyle:'medium',timeStyle:'short'})

function Edit({item,busy,save,close}:{
  item:ActionItem; busy:boolean; save:(fields:Fields)=>void; close:()=>void
}) {
  return <form className="vaultForm actionEditor" onSubmit={e=>{
    e.preventDefault()
    const inputs=new FormData(e.currentTarget)
    const value=(key:string)=>String(inputs.get(key)||'').trim()
    if(value('task')) save({task:value('task'),owner:value('owner')||null,due:value('due')||null,completed:inputs.has('completed')})
  }}>
    <label>Action<input name="task" maxLength={320} defaultValue={item.task} required autoFocus
      onChange={e=>e.target.setCustomValidity(e.target.value.trim()?'':'Enter an action.')}/></label>
    <div className="pair">
      <label>Owner<input name="owner" maxLength={120} defaultValue={item.owner||''} placeholder="Unassigned"/></label>
      <label>Due date<input name="due" maxLength={120} defaultValue={item.due||''} placeholder="No date"/></label>
    </div>
    <label className="taskCompletion"><input name="completed" type="checkbox" defaultChecked={!!item.completed}/>Completed</label>
    <div className="confirm">
      <button className="outline" type="button" disabled={busy} onClick={close}>Cancel</button>
      <button className="solid" disabled={busy}>Apply changes</button>
    </div>
  </form>
}

function Details({item,title,revision,saved}:{item:ActionItem;title:string;revision:string;saved?:number}) {
  return <details>
    <summary>{item.source?'Source quote':'Source details'}</summary>
    {item.source?<blockquote>{item.source}</blockquote>:<small>No verified quote was available. Review the wording yourself.</small>}
    <small>{title} · Revision {revision.slice(0,8)}{saved?' · Saved '+when(saved):''}</small>
  </details>
}

export function ReviewActions({project,busy,act,onDraft,review}:Props & {review:Review}) {
  const [rows,setRows]=useState(()=>review.items.map((row,index)=>({
    task:row.task,owner:row.owner,due:row.due,completed:!!row.completed,source:row.source,slot:row.slot??index,
  })))
  const saved=(slot:number)=>project.commitments?.some(c=>c.revision===review.revision && c.slot===slot)
  const [selection,setSelection]=useState(()=>rows.map(row=>!row.completed&&!saved(row.slot)))
  const [editing,setEditing]=useState<number>()
  const [accepted,setAccepted]=useState(false)
  const selected=rows.filter((row,i)=>selection[i] && !saved(row.slot))
  const disabled=busy||editing!==undefined
  if(review.project && review.project!==project.id && !accepted) {
    return <div className="vaultConfirm">
      <b>These actions came from a different project.</b>
      <p>Switch back to the original project, or review the actions and their source quotes before copying them to {project.name}.</p>
      <button className="outline" onClick={()=>setAccepted(true)}>Review import</button>
    </div>
  }
  return <div className="commitments">
    <div className="vaultLine"><b>{review.title}</b><small>{selected.length} selected</small></div>
    <small>Check each owner and date. Saving keeps the selected actions and their original quotes in {project.name}.</small>
    {rows.map((row,i)=><div className="commitment" key={i}>
      <div className="vaultLine">
        <input aria-label={'Include '+row.task} type="checkbox" checked={selection[i]&&!saved(row.slot)}
          disabled={disabled||saved(row.slot)} onChange={()=>setSelection(values=>values.map((v,j)=>j===i?!v:v))}/>
        <b>{row.task}</b>
        {saved(row.slot)?<small>Saved</small>:<button className="icon" aria-label={'Edit action '+(i+1)} title="Edit action"
          disabled={disabled} onClick={()=>setEditing(i)}><NotePencilIcon size={17}/></button>}
      </div>
      {editing===i?<Edit item={row} busy={busy} close={()=>setEditing(undefined)} save={fields=>{
        setRows(current=>current.map((r,j)=>i===j?{...r,...fields,completed:!!fields.completed}:r))
        setEditing(undefined)
      }}/>:<small>{row.owner||'Unassigned'} · {row.due||'No due date'}{row.completed?' · Completed':''}</small>}
      <Details item={row} title={review.title} revision={review.revision}/>
    </div>)}
    <div className="vaultTools">
      {onDraft && <button className="outline" disabled={disabled||!selected.some(c=>!c.completed)}
        onClick={()=>onDraft(selected,{id:project.id,name:project.name})}>Draft follow-up</button>}
      <button className="solid" disabled={disabled||!selected.length}
        onClick={()=>void act('commitments',{name:review.title,revision:review.revision,rows:selected})}>
        <CheckIcon size={16}/>Save selected actions
      </button>
    </div>
    <small>Drafting opens a new chat with the selected open actions. Nothing is sent.</small>
  </div>
}

function ActionRow({item,project,busy,act}:Props & {item:Commitment}) {
  const [mode,setMode]=useState<''|'edit'|'delete'|'remind'>('')
  const [due,setDue]=useState('')
  const reminder=project.schedules.find(j=>j.commitment_id===item.id&&!j.completed)
  const close=()=>setMode('')
  const perform=async(op:string,args:object={})=>{
    if(await act(op,{item:item.id,version:item.version,...args})) close()
  }
  return <div className="commitment">
    <div className="vaultLine">
      <input type="checkbox" checked={!!item.completed} aria-label={'Mark '+item.task+(item.completed?' open':' done')}
        disabled={busy||!!mode} onChange={()=>void perform('change_action',{fields:{
          task:item.task,owner:item.owner,due:item.due,completed:!item.completed,
        }})}/>
      <b className={item.completed?'isDone':''}>{item.task}</b>
      {!item.completed&&!reminder && <button className="icon" aria-label={'Remind me about '+item.task} title="Set a reminder"
        disabled={busy} onClick={()=>setMode('remind')}><AlarmIcon size={17}/></button>}
      <button className="icon" title="Edit action" aria-label={'Edit '+item.task} disabled={busy} onClick={()=>setMode('edit')}>
        <NotePencilIcon size={17}/></button>
      <button className="icon" title="Delete action" aria-label={'Delete '+item.task} disabled={busy} onClick={()=>setMode('delete')}>
        <TrashIcon size={16}/></button>
    </div>
    <small>{item.owner||'Unassigned'} · {item.due||'No due date'}</small>
    {reminder && <small>{reminder.failure?'Reminder failed':reminder.enabled?'Reminder on '+when(reminder.due):'Reminder paused'} · Manage in Schedules. Completing this action cancels its pending reminder.</small>}
    {mode==='edit' && <Edit item={item} busy={busy} save={fields=>void perform('change_action',{fields})} close={close}/>}
    {mode==='delete' && <div className="vaultConfirm">
      <b>Delete this action, its quote and its linked reminders?</b>
      <div className="confirm">
        <button className="outline" disabled={busy} onClick={close}>Cancel</button>
        <button className="danger" disabled={busy} onClick={()=>void perform('remove_action')}>Delete</button>
      </div>
    </div>}
    {mode==='remind' && <form className="vaultForm" onSubmit={e=>{
      e.preventDefault();void perform('remind',{due:new Date(due).getTime()/1000})
    }}>
      <label>Reminder date and time<input type="datetime-local" value={due} required onChange={e=>setDue(e.target.value)}/></label>
      <small>Choose the exact local date. Results appear in Schedules while Fold is running with the vault unlocked.</small>
      <div className="confirm"><button className="outline" type="button" disabled={busy} onClick={close}>Cancel</button>
        <button className="solid" disabled={busy||!due}>Set reminder</button></div>
    </form>}
    <Details item={item} title={item.title} revision={item.revision} saved={item.saved}/>
  </div>
}

export function SavedActions(props:Props) {
  const {project,busy,onDraft}=props
  if(!project.commitments?.length) return <p className="emptyProject">Use Action items in chat to extract, review and save commitments here.</p>
  const open=project.commitments.filter(c=>!c.completed)
  const done=project.commitments.filter(c=>c.completed)
  return <div className="commitments">
    <div className="vaultLine"><b>{open.length} open · {done.length} completed</b>
      {open.length>0&&onDraft&&<button className="link" disabled={busy} onClick={()=>onDraft(open.slice(0,20),{id:project.id,name:project.name})}>
        {open.length>20?'Draft from latest 20':'Draft follow-up'}</button>}</div>
    {[...open,...done].map(c=><ActionRow key={c.id+'-'+c.version} {...props} item={c}/>)}
  </div>
}
