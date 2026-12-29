import { expireSession, hasSession, projectHeaders } from './projectApi'

export type StoredFlow = {id:string; name:string; graph:string}

async function request<T>(body:object, signal:AbortSignal):Promise<T> {
  const session = projectHeaders()
  const response = await fetch('/api/agent/templates', {
    method:'POST', headers:{'content-type':'application/json','x-fold':'1',...session},
    body:JSON.stringify(body), signal,
  })
  if (response.status===401) expireSession(session)
  const data = await response.json().catch(()=>undefined)
  signal.throwIfAborted()
  if (!hasSession() || projectHeaders()['x-fold-session']!==session['x-fold-session']) {
    throw new Error('The vault session changed. Unlock Projects and reopen Agent mode.')
  }
  if (!response.ok || !data) {
    throw new Error(typeof data?.detail==='string' ? data.detail : 'Could not access saved workflows.')
  }
  return data
}

export async function listFlows(signal:AbortSignal):Promise<StoredFlow[]> {
  return (await request<{flows:StoredFlow[]}>({op:'list'},signal)).flows
}
export async function saveFlow(flow:StoredFlow,signal:AbortSignal):Promise<StoredFlow> {
  return (await request<{flow:StoredFlow}>({op:'save',flow},signal)).flow
}
export async function deleteFlow(id:string,signal:AbortSignal):Promise<void> {
  await request({op:'delete',id},signal)
}
