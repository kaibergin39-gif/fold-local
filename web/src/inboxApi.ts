import { useEffect, useState } from 'react'
import { expireSession, hasSession, projectHeaders } from './projectApi'

export type RequestScope={id:string; kind:'research'|'search'|'page'; query:string; searches:number; pages:number}
export type Job={
  id:string; name:string; due:number; repeat:'once'|'daily'|'weekly'; enabled:boolean; completed:boolean
  online:boolean; project:string; memory:boolean; running:boolean; waiting:boolean; steps:string[]; public:RequestScope[]
}
export type Item={
  id:string; job:string; name:string; created:number; updated:number; revision:string; preview:string
  read:boolean; archived:boolean; detail:string; status:'done'|'review'|'tool'|'choice'|'online'|'failed'|'running'|'stopped'
}
export type Detail=Item & {text:string; trace:{kind:string; title:string; message:string; evidence?:string; sources?:{url:string; title:string}[]}[]}
type Counts={unread:number; waiting:number; running:number}
export type Mailbox=Counts & {items:Item[]; jobs:Job[]; background:boolean}
export function notifyInbox() { window.dispatchEvent(new Event('fold-inbox-change')) }

export async function inbox<T=unknown>(body:object,signal?:AbortSignal):Promise<T> {
  const session=projectHeaders()
  const response=await fetch('/api/agent/inbox',{method:'POST',signal,body:JSON.stringify(body),
    headers:{'content-type':'application/json','x-fold':'1',...session}})
  if (response.status===401) expireSession(session)
  const data=await response.json().catch(()=>undefined)
  signal?.throwIfAborted()
  if (!hasSession() || projectHeaders()['x-fold-session']!==session['x-fold-session'])
    throw new Error('Vault session changed. Reopen Agent Inbox.')
  if (!response.ok || !data)
    throw new Error(typeof data?.detail==='string'?data.detail:'Could not access Agent Inbox.')
  return data
}

// Never unlock, fetch content, or extend an idle session to draw a sidebar badge.
export function useInboxCount() {
  const [unread,setUnread]=useState(0)
  useEffect(()=>{
    let active:AbortController|undefined
    const refresh=()=>{
      active?.abort()
      if (!hasSession()) {setUnread(0);return}
      if (document.hidden) return
      active=new AbortController()
      void inbox<Counts>({op:'count'},active.signal).then(data=>setUnread(data.unread)).catch(()=>{})
    }
    const timer=setInterval(refresh,15000)
    const events=['fold-vault-lock','fold-vault-unlock','fold-inbox-change','fold-project-change']
    events.forEach(event=>window.addEventListener(event,refresh))
    document.addEventListener('visibilitychange',refresh)
    refresh()
    return ()=>{
      clearInterval(timer)
      active?.abort()
      events.forEach(event=>window.removeEventListener(event,refresh))
      document.removeEventListener('visibilitychange',refresh)
    }
  },[])
  return unread
}
