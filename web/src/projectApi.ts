import { activityUnlock, activityLock, intentFor, logged, type Mode, type Usage } from './activityLog'
import type { Chat } from './client'
import type { Commitment } from './Commitments'
import { withSources } from './Web'

export type Entry = {memory_type:'fact'|'style'|'reference'; requires_memory:boolean; id:string; name:string; kind:'memory'|'chat'|'file'; added:number; size:number}
export type Passage = {document:string; name:string; section:number; excerpt:string}
export type Answer = {id:string; question:string; text:string; created:number; sources:Passage[]}
export type Job = {commitment_id?:string; failure?:string; failed_at?:number; id:string; name:string; kind:string; due:number; repeat:string; enabled:boolean; completed:boolean; running:boolean; text:string; results:Answer[]}
export type Project = {commitments:Commitment[]; id:string; name:string; items:Entry[]; answers:Answer[]; schedules:Job[]}
export type Snapshot = {background:boolean; projects:Project[]}
export type ChatScope = {id:string; name:string; memory:boolean}
export type ProjectChoices = {
  projects:{id:string; name:string; files:number; memories:number; empty?:boolean}[]
  semantic:boolean
}

let token = ''
let epoch = 0
const events = typeof BroadcastChannel==='undefined'?undefined:new BroadcastChannel('fold-vault-lock')
function clearSession() {
  epoch++
  token=''
  activityLock()
  window.dispatchEvent(new Event('fold-vault-lock'))
}
type Change = {id:string; op:'edit'|'delete'|'remove'|'rename'; name?:string}
function changed(detail:Change) {
  window.dispatchEvent(new CustomEvent('fold-project-change', {detail}))
}
events?.addEventListener('message',e=>{
  if (e.data==='lock') clearSession()
  else if (token && e.data?.id) changed(e.data)
})
// Check an idle tab without extending the server-side session.
window.setInterval(()=>{
  if (token) void command({op:'choices'}).catch(()=>{})
}, 60000)
export const hasSession = () => !!token
export function projectHeaders(): Record<string,string> {
  if (!token) throw new Error('Unlock Projects before using private context.')
  return {'x-fold-session':token}
}
export function expireSession(sent?:Record<string,string>) {
  // A slow 401 from an earlier request must not lock a newly opened session.
  if (token && (!sent || sent['x-fold-session']===token)) clearSession()
}
export async function lockVault() {
  const old = token
  clearSession()
  if (!old) return
  const response = await fetch('/api/projects/manage', {
    method:'POST', headers:{'x-fold':'1','x-fold-session':old,'content-type':'application/json'},
    body:JSON.stringify({op:'lock'}),keepalive:true,
  })
  if (!response.ok) throw new Error('Lock could not be confirmed. Unlock again and choose Lock, or stop Fold.')
  events?.postMessage('lock')
}

async function post(path:string, data:object, signal?:AbortSignal, headers?:Record<string,string>) {
  const session=epoch
  const res = await fetch('/api/projects/' + path, {signal,method:'POST',
    headers:{'x-fold':'1','x-fold-session':token,...(headers || {'content-type':'application/json'})},
    body:data instanceof File ? data : JSON.stringify(data)})
  if (session!==epoch) {
    // Drop an old response even if the body is still streaming when the vault locks.
    void res.body?.cancel().catch(()=>{})
    throw new Error('The vault session changed.')
  }
  if (res.status===401) clearSession()
  if (!res.ok) {
    const err = await res.json().catch(()=>({}))
    throw new Error(err.detail || 'Could not open the project. Check that Fold is running.')
  }
  return res
}
async function json<T>(path:string,data:object,headers?:Record<string,string>):Promise<T> {
  const session=epoch
  const value=await (await post(path,data,undefined,headers)).json()
  if (session!==epoch) throw new Error('The vault session changed.')
  return value
}
export async function unlock(passphrase:string,create:boolean):Promise<Snapshot> {
  const {token:session,activity_mode,activity_revision,activity_titles,...rest}=await json<Snapshot & {
    token:string;activity_mode?:Mode;activity_revision?:number;activity_titles?:boolean
  }>('unlock',{passphrase,create})
  epoch++
  token=session
  activityUnlock({headers:projectHeaders,expire:expireSession},activity_mode,activity_revision,activity_titles)
  window.dispatchEvent(new Event('fold-vault-unlock'))
  return rest
}
function usage(data:{op:string;[key:string]:unknown}):Usage|undefined {
  switch(data.op) {
    case 'new': return {action:'project',intent:'create'}
    case 'search': return {action:'project_search',intent:'search',project:true}
    case 'add': return {action:data.kind==='chat'?'project':'memory',intent:'save',project:true}
    case 'edit': case 'rename': case 'change_action': return {action:'project',intent:'update'}
    case 'delete': case 'remove': case 'forget': case 'remove_action': return {action:'project',intent:'remove'}
    case 'commitments': return {action:'actions',project:true,intent:'save'}
    case 'remind': case 'schedule': return {action:'schedule',intent:'create',project:true}
    case 'unschedule': return {action:'schedule',intent:'remove',project:true}
    case 'retry': case 'pause': case 'resume': return {action:'schedule',intent:data.op,project:true}
    default: return
  }
}
export async function command<T=Snapshot>(data:{op:string;project?:string;[key:string]:unknown}):Promise<T> {
  const result=await logged(usage(data),()=>json<T>('manage',data))
  if (data.project && ['edit','remove','delete','rename'].includes(data.op)) {
    const change:Change={id:data.project,op:data.op as Change['op']}
    if (change.op==='rename') change.name=String(data.name).trim()
    changed(change)
    // Share only the invalidated ID. Other tabs can reload a renamed project.
    events?.postMessage({id:change.id,op:change.op})
  }
  return result
}
export const upload = (file:File,project:string) =>
  logged({action:'index',attachment:true,project:true},()=>json<Snapshot>('index',file,
    {'x-filename':encodeURIComponent(file.name),'x-project':project}))

export async function ask(project:string,text:string,signal:AbortSignal,progress:(msg:string,s?:Passage[])=>void) {
  return logged({action:'project_ask',intent:intentFor(text),project:true},()=>answer(project,text,signal,progress),signal)
}

async function answer(project:string, text:string, signal:AbortSignal, progress:(msg:string,s?:Passage[])=>void) {
  const session=epoch
  const res=await post('manage',{op:'ask',project,text},signal)
  if (!res.body) throw new Error('No response from the model.')
  const reader=res.body.pipeThrough(new TextDecoderStream()).getReader()
  let pending=''
  try {
    while (true) {
      const {done,value}=await reader.read()
      if (session!==epoch) throw new Error('The vault session changed.')
      if (done) throw new Error('The local connection closed.')
      const lines=(pending+value).split('\n')
      pending=lines.pop()!
      for (const line of lines) {
        const part=JSON.parse(line)
        if (part.error) throw new Error(part.error)
        if (part.done) return part.answer as Answer
        progress(part.progress,part.passages)
      }
    }
  } finally { await reader.cancel().catch(()=>{}) }
}

export function conversationText(chat:Chat) {
  return chat.turns.filter(t=>t.answer).map(t=>'You\n'+t.prompt+'\n\nFold\n'+withSources(t)).join('\n\n')
}
export function asText(answer: Answer) {
  const refs = answer.sources.map((s,i)=>'['+(i+1)+'] '+s.name+' · Passage '+s.section+'\n'+s.excerpt)
  return [answer.question,answer.text,...refs].join('\n\n')
}
export function downloadText(text:string) {
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob([text],{type:'text/plain;charset=utf-8'}))
  a.download='Fold project.txt'
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}
