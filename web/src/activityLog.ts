// Activity is ephemeral by default. Titles require a second, encrypted-only
// opt-in. Never forward a Turn, Step, attachment or tool request.
import type { Graph, Kind } from './agentGraph'
import type { Tool } from './connectorCatalog'
import type { Turn } from './client'

export const activityNames = {
  chat:'Chat', actions:'Action items', web_search:'Web search', web_page:'Web page',
  web_followup:'Page follow-up', research:'Research', deep:'Deep Research', image:'Image generation',
  voice:'Transcription', document:'Document read', project:'Project update', project_search:'Project search',
  project_ask:'Project question', index:'Document indexing', memory:'Personal memory', skills:'Skills',
  meeting:'Meeting follow-up', edit:'Editing workflow', brief:'Executive brief', evaluate:'Quality tests',
  mcp:'Local MCP', scan:'Read a scan', github:'GitHub lookup', crossref:'Crossref lookup',
  zotero:'Zotero lookup', mac:'Mac import', agent:'Agent workflow', background:'Background workflow',
  schedule:'Schedule', scheduled_task:'Scheduled task',
}
export type Action=keyof typeof activityNames
export type Mode='session'|'vault'|'paused'
type Status='completed'|'failed'|'stopped'|'waiting'
type Intent='summarize'|'compare'|'draft'|'plan'|'explain'|'question'|'translate'|'calculate'|'analyze'|
  'brainstorm'|'rewrite'|'extract'|'reminder'|'search'|'update'|'save'|'remove'|'create'|'retry'|
  'pause'|'resume'|'import'|'ask'|'meeting'|'brief'|'edit'|''
export type Usage={
  action:Action;intent?:Intent;project?:boolean;memory?:boolean;skills?:number;attachment?:boolean
  think?:boolean;approval?:'once'|'remember'|'granted'|'deny'|'scheduled'|'run'|''
  kinds?:Kind[];tools?:Tool[];searches?:number;pages?:number
  browser?:'render'|'navigate'
}
export type Entry=Usage & {id:string;status:Status;seconds:number;created:number;label?:string}
type Access={headers:()=>Record<string,string>;expire:(sent:Record<string,string>)=>void}
type LogState={mode:Mode;revision:number;tab:Entry[];warning:string;unlocked:boolean;titles:boolean}
export type Archive={mode:Mode;revision:number;entries:Entry[];titles:boolean}

const cap=500
let generation=0
let access:Access|undefined
let state:LogState={mode:'session',revision:0,tab:[],warning:'',unlocked:false,titles:false}
// Other tabs never receive entries, labels or credentials. Refresh the
// server-owned recording preference after a change in another unlocked tab.
const channel=typeof window!=='undefined' && typeof BroadcastChannel!=='undefined'?
  new BroadcastChannel('fold-activity'):undefined
function refreshSettings() {
  if (access) void manageLog({op:'list'}).then(notifyPanel).catch(()=>{})
}
channel?.addEventListener('message',refreshSettings)
function notifyPanel() {
  if (typeof window!=='undefined') window.dispatchEvent(new Event('fold-activity-saved'))
}
const listeners=new Set<()=>void>()
export const getLog=()=>state
export function subscribeLog(notify:()=>void) {
  listeners.add(notify)
  return ()=>{listeners.delete(notify)}
}
function update(fields:Partial<LogState>) {
  state={...state,...fields}
  listeners.forEach(fn=>fn())
}
export function activityUnlock(auth:Access,mode:Mode='session',revision=0,titles=false) {
  generation++
  access=auth
  update({mode,revision,unlocked:true,warning:'',titles:mode==='vault'&&titles})
}
export function activityLock() {
  generation++
  access=undefined
  update({mode:state.mode==='paused'?'paused':'session',revision:0,unlocked:false,tab:[],warning:'',titles:false})
}
class SettingsChanged extends Error {}
async function request<T>(body:object,signal?:AbortSignal):Promise<T> {
  const auth=access
  if (!auth) throw new Error('Unlock your vault to view encrypted history.')
  const session=auth.headers()
  const response=await fetch('/api/activity',{
    method:'POST',headers:{'content-type':'application/json','x-fold':'1',...session},
    body:JSON.stringify(body),signal,
  })
  if (response.status===401) auth.expire(session)
  if (response.status===409) throw new SettingsChanged('Activity settings changed. Refresh and try again.')
  if (!response.ok) throw new Error('Could not update the activity log. Check your vault and try again.')
  const value=await response.json()
  signal?.throwIfAborted()
  if (access!==auth) throw new Error('The vault session changed.')
  return value
}
type Command={op:'list'}|{op:'clear'}|{op:'mode';mode:Mode}|{op:'label';id:string;label:string}
  |{op:'titles';enabled:boolean;revision:number}
export async function manageLog(cmd:Command,signal?:AbortSignal):Promise<Archive> {
  if (!access && (cmd.op==='label'||cmd.op==='titles'||(cmd.op==='mode' && cmd.mode==='vault')))
    throw new Error('Unlock your vault to use encrypted history.')
  const archive:Archive=access ? await request<Archive>(cmd,signal) : {
    mode:cmd.op==='mode' && cmd.mode==='paused'?'paused':cmd.op==='mode'?'session':state.mode,
    revision:state.revision,entries:[],titles:false,
  }
  if (archive.revision<state.revision) throw new Error('Refresh to see your latest history.')
  if (cmd.op==='clear'||cmd.op==='mode'||archive.revision!==state.revision) generation++
  const tab=cmd.op==='clear'?[]:state.tab
  update({mode:archive.mode,revision:archive.revision,tab,warning:tab.length?state.warning:'',
    titles:archive.mode==='vault'&&archive.titles===true})
  if (access && (cmd.op==='mode'||cmd.op==='clear'||cmd.op==='titles')) channel?.postMessage('refresh')
  return archive
}
// Reject the whole first line on URL, credential or identifier indicators.
// The server independently checks this before accepting an automatic title.
const sensitive=/password|passwd|passphrase|secret|credential|token|bearer|private key|api[ -]?key|access key|login|authorization|\b(?:pin|pwd|otp|key|auth|www|http|https|ftp|ssh|sk|ghp|gho)\b|\d{5}|[a-z0-9-]{24}|[a-z0-9]{3,}\d+[a-z0-9]{3,}/i
export function safeTitle(value:string) {
  const first=value.split(/[\n\r\u2028\u2029]/,1)[0].trim().replace(/\.$/,'')
  if (!first||sensitive.test(first)||/[^\p{L}\p{Nd} ,?!'’-]/u.test(first)) return ''
  return [...first.replace(/ +/g,' ')].slice(0,80).join('').trim()
}
const named=new Set<Action>(['chat','research','deep','web_search','web_page','web_followup','agent','schedule'])
export function track(usage:Usage,manualTitle='') {
  const epoch=generation
  const title=state.titles && state.mode==='vault' && named.has(usage.action)?safeTitle(manualTitle):''
  const started=performance.now()
  let finished=false
  return (status:Status)=>{
    if (finished || epoch!==generation || state.mode==='paused') return
    finished=true
    const event={...usage,status,seconds:Math.min(86400,Math.round((performance.now()-started)/10)/100)}
    const keep=(warning='')=>{
      if (epoch!==generation) return
      const entry:Entry={...event,id:crypto.randomUUID(),created:Date.now()/1000}
      update({tab:[entry,...state.tab.slice(0,cap-1)],warning:warning||state.warning})
    }
    if (access && state.mode==='vault') {
      void request({op:'record',revision:state.revision,event,title:title||undefined},AbortSignal.timeout(10000))
        .then(()=>{if (epoch===generation) notifyPanel()})
        .catch(e=>{
          if (e instanceof SettingsChanged) refreshSettings()
          else keep('Some entries could only be kept in this tab. Check your vault settings.')
        })
    } else keep()
  }
}

export async function logged<T>(usage:Usage|undefined,run:()=>Promise<T>,signal?:AbortSignal):Promise<T> {
  if (!usage) return run()
  const finish=track(usage)
  try {
    const value=await run()
    finish(usage.approval==='deny'?'stopped':'completed')
    return value
  } catch (e) {
    finish(signal?.aborted?'stopped':'failed')
    throw e
  }
}

// Only a category survives. An unknown task remains unclassified.
const intents:[RegExp,Intent][]=[
  [/\b(summari[sz]e|summary|recap|briefing|tldr)\b/i,'summarize'],
  [/\b(compare|comparison|differences?|contrast|versus)\b/i,'compare'],
  [/\b(rewrite|proofread|revise|polish|edit)\b/i,'rewrite'],
  [/\b(translate|translation)\b/i,'translate'],
  [/\b(calculate|total|sum|average|percentage|count)\b/i,'calculate'],
  [/\b(brainstorm|inspiration|ideas)\b/i,'brainstorm'],
  [/\b(plan|roadmap|itinerary|agenda)\b/i,'plan'],
  [/\b(extract|identify|list)\b/i,'extract'],
  [/\b(draft|compose|write|email|letter|reply)\b/i,'draft'],
  [/\b(analy[sz]e|analysis|evaluate)\b/i,'analyze'],
  [/\b(explain|describe|outline)\b/i,'explain'],
  [/\b(search|find|look up)\b/i,'search'],
  [/^(what|who|where|why|how|when|which)\b|\?/i,'question'],
]
export function intentFor(prompt:string):Intent {
  const start=prompt.trim().slice(0,700)
  return intents.find(([re])=>re.test(start))?.[1]||''
}
export function chatUsage(t:Turn,think:boolean):Usage {
  const action=t.mode==='research'?t.research?.mode==='deep'?'deep':'research':
    t.web?t.web.kind==='page'?'web_page':'web_search':t.page?'web_followup':t.mode
  return {action,intent:t.mode==='actions'?'extract':intentFor(t.prompt),think,
    attachment:!!(t.file||t.options?.reference),skills:t.skills?.length||0,project:!!t.project,memory:!!t.project?.memory,
    browser:t.web?.browser??t.research?.browser,approval:t.web||t.research?'once':''}
}
export function trackAgent(graph:Graph,memory=false,name='') {
  const usage:Usage={action:'agent',kinds:[],tools:[],approval:'run'}
  const finish=track(usage,name)
  const seen=new Set<string>()
  const done=new Set<string>()
  return {finish,step(row:{id:string;status:string;usage?:{searches:number;pages:number}}) {
    const s=graph.steps.find(n=>n.id===row.id)
    if (!s) return
    if (row.status==='done' && !done.has(s.id)) {
      done.add(s.id)
      if (s.kind==='tool') usage.tools!.push(s.tool)
      if (s.kind==='tool'||s.kind==='web'||s.kind==='research') usage.approval='once'
      if ((s.kind==='web'||s.kind==='research') && row.usage) {
        if (s.browser && usage.browser!=='navigate') usage.browser=s.browser
        usage.searches=(usage.searches||0)+row.usage.searches
        usage.pages=(usage.pages||0)+row.usage.pages
      }
    }
    if (seen.has(row.id)) return
    seen.add(row.id)
    usage.kinds!.push(s.kind)
    if (s.kind==='project') {usage.project=true;usage.memory=memory}
    if (s.kind==='write'||s.kind==='project') usage.skills=(usage.skills||0)+s.skills.length
    if (s.kind==='specialist') usage.intent=usage.intent||s.mode
    if (['research','write','project'].includes(s.kind)) usage.intent=usage.intent||intentFor(s.prompt)
  }}
}

export const statuses={completed:'Completed',failed:'Failed',waiting:'Needs review',stopped:'Stopped'}
const approvals={once:'Approved once',remember:'Approved for tab',granted:'Used tab permission',
  deny:'Declined',scheduled:'Scheduled',run:'Run approved'}
const when=new Intl.DateTimeFormat(undefined,{dateStyle:'medium',timeStyle:'short'})

function day(value:Date) {
  return new Date(value.getTime()-value.getTimezoneOffset()*60000).toISOString().slice(0,10)
}
export function describeActivity(row:Entry,labels:Record<Kind,string>,tools:Record<Tool,{title:string}>) {
  const agent=row.kinds?.length
  const online=['web_search','web_page','research','deep','github','crossref'].includes(row.action) ||
    row.kinds?.some(k=>k==='web'||k==='research')
  const features=[online?'Web':'Local',row.project?'Project':'',row.memory?'Memory':'',
    row.attachment?'Attachment':'',row.think?'Think':'',row.skills?row.skills+' skill'+(row.skills===1?'':'s'):'',
    agent?agent+' node'+(agent===1?'':'s'):'',row.approval?approvals[row.approval]:'',
    row.searches?row.searches+' search'+(row.searches===1?'':'es'):'',
    row.pages?row.pages+' page'+(row.pages===1?'':'s'):'',
    row.browser==='navigate'?'Playwright + Agent Browser':row.browser==='render'?'Playwright':'',
    row.tools?.length?row.tools.length+' tool'+(row.tools.length===1?'':'s'):'',
    ...new Set(row.tools?.map(id=>tools[id].title))].filter(Boolean)
  const route=row.kinds?.map(k=>labels[k]).join(' → ')
  const stamp=new Date(row.created*1000)
  const title=activityNames[row.action]+(row.intent?' · '+row.intent:'')
  const status=statuses[row.status]
  const date=day(stamp)
  const detail=features.join(' · ')
  const time=when.format(stamp)
  const searchable=[date,time,title,row.label,row.action,row.status,status,detail,route,...row.tools||[]]
    .join(' ').toLowerCase()
  return {row,date,time,title,status,detail,route,searchable}
}

type Filters={search:string;status:string;action:string;from:string;to:string}
export function searchActivity(rows:ReturnType<typeof describeActivity>[],filters:Filters) {
  const {search,status,action,from,to}=filters
  const words=search.toLowerCase().trim().split(/\s+/)
  return rows.filter(item=>
    (!status||item.row.status===status)&&(!action||item.row.action===action)&&
    (!from||item.date>=from)&&(!to||item.date<=to)&&words.every(word=>item.searchable.includes(word)))
}
