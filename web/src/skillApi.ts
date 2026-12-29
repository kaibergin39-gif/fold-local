import { logged, type Usage } from './activityLog'
import { expireSession, hasSession, projectHeaders } from './projectApi'

export type Skill = {id:string; name:string; description:string; instructions:string}

async function request<T>(data:{op:string; [key:string]:unknown}, signal:AbortSignal):Promise<T> {
  const intent:Usage['intent']=data.op==='delete'?'remove':data.op==='save'?'save':data.op==='preview'?'import':''
  return logged(intent?{action:'skills',intent}:undefined,()=>send<T>(data,signal),signal)
}

async function send<T>(data:{op:string;[key:string]:unknown},signal:AbortSignal):Promise<T> {
  const session = data.op==='preview' || (data.op==='list' && !hasSession()) ? undefined : projectHeaders()
  const response = await fetch('/api/skills', {
    method:'POST', headers:{'x-fold':'1','content-type':'application/json',...session},
    signal, body:JSON.stringify(data),
  })
  if (response.status===401 && session) expireSession(session)
  const result = await response.json().catch(()=>undefined)
  signal.throwIfAborted()
  if (session && (!hasSession() || projectHeaders()['x-fold-session']!==session['x-fold-session'])) {
    throw new Error('The vault session changed. Reopen Skills to reload the library.')
  }
  if (!response.ok || !result) {
    throw new Error(typeof result?.detail==='string' ? result.detail : 'Could not access skills. Check that Fold is running.')
  }
  return result
}

export const listSkills = (signal:AbortSignal,defaultsOnly=false) =>
  request<{skills:Skill[]; defaults?:string[]}>({op:'list',defaults_only:defaultsOnly},signal)
export const saveSkillDefaults = (ids:string[],signal:AbortSignal) => request<{ok:true}>({op:'defaults',ids},signal)
export const saveSkill = (skill:Skill,signal:AbortSignal) => request<{skill:Skill}>({op:'save',skill},signal)
export const deleteSkill = (id:string,signal:AbortSignal) => request<{ok:true}>({op:'delete',id},signal)

export async function previewSkill(file:File,signal:AbortSignal) {
  if (!/\.(md|txt)$/i.test(file.name)) throw new Error('Choose a Markdown (.md) or plain text (.txt) skill file.')
  if (file.size>32*1024) throw new Error('Choose a skill file of 32 KiB or less.')
  const bytes = await file.arrayBuffer()
  signal.throwIfAborted()
  let text:string
  try { text = new TextDecoder('utf-8',{fatal:true}).decode(bytes) }
  catch { throw new Error('Save the skill as UTF-8 text and try again.') }
  return request<{skill:Skill}>({op:'preview',filename:file.name,text},signal)
}
