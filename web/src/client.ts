import { chatUsage, logged, track } from './activityLog'
import { expireSession, projectHeaders, type ChatScope } from './projectApi'
import type { Skill } from './skillApi'
import { actionSummary, type ActionItem } from './ActionItems'

export type Attachment = { name: string; text: string }
// Absence always means the original text-only reader.
export type BrowserMode = 'render' | 'navigate'
export type BrowserOptions = {browser?:BrowserMode; focus?:string}
export type WebRequest = BrowserOptions & {kind: 'search' | 'page'; value: string}
export type Source = {title: string; url: string; excerpt: string; read?: boolean; pageText?: string; writerExcerpt?: string; browser?:BrowserMode}
export type Depth = 'brief' | 'balanced' | 'detailed'
export type Budget = {searches:number; pages:number}
export type ResearchJob = Budget & {topic:string; mode?:'deep'; browser?:BrowserMode}
export type ImageOptions = {
  shape: 'square' | 'landscape' | 'portrait'
  size: 'draft' | 'standard' | 'large'
  seed: string
  reference?: {name: string; file: Blob}
}
export const defaults: ImageOptions = {shape:'square', size:'draft', seed:''}
export type Picture = {
  file: Blob; seed: number; width: number; height: number; seconds: number; peakGB: number
}
export type Progress = {label: string; detail?: string; step?: number; total?: number}
export type Mode = 'image' | 'chat' | 'actions'
export type ProjectContext = {
  semantic: boolean
  matches: {name:string; kind:'file'|'chat'|'memory'; section:number; excerpt:string;
    match:'keyword'|'semantic'|'both'|'preference'|'overview'}[]
}
export type Turn = {
  manualTitle?:string
  agentStep?:boolean
  connector?:string
  project?: ChatScope
  skills?: Skill[]
  skillRemoved?: boolean
  projectContext?: ProjectContext
  privateHistory?: boolean
  id: string
  mode: Mode | 'research'
  prompt: string
  file?: Attachment
  answer: string
  saved?: boolean
  error?: string
  activity?: Progress[]
  actions?: ActionItem[]
  options?: ImageOptions
  image?: Picture
  proposal?: string
  web?: WebRequest
  webProposal?: string
  sources?: Source[]
  page?: Source
  detail?: Depth
  research?: ResearchJob
  researchTiming?: {start:number; end?:number}
  usage?: Budget
}
export type Chat = {
  updated?:number
  privateDraft?:boolean
  manualDraft?:boolean
  project?: ChatScope
  skills?: Skill[]
  id: string; turns: Turn[]; draft: string; file?: Attachment; mode: Mode; imageDraft: string; options: ImageOptions
  draftLabel?:string
  webDraft?: string
  webOptions?: BrowserOptions
  page?: Source
}
export type State = 'loading' | 'ready' | 'error' | 'disconnected' | 'rendering'

export function newChat(): Chat {
  return { id: crypto.randomUUID(), turns: [], draft: '', imageDraft: '', mode: 'chat', options: defaults }
}

export function title(chat: Chat) {
  const first = chat.turns[0]
  if (!first && chat.privateDraft) return 'Draft · Private'
  if (!first && !chat.draftLabel) {
    const draft=(chat.draft||chat.imageDraft||chat.webDraft||chat.file?.name||'').trim().split('\n')[0]
    if(draft) return 'Draft · '+draft.slice(0,72)
  }
  if (!first && chat.draftLabel) return chat.draftLabel
  if (!first && chat.skills?.length) return 'Draft · '+chat.skills[0].name
  return (first?.web?.value || first?.prompt)?.split('\n')[0].slice(0, 80) || 'New chat'
}

export async function status(): Promise<State> {
  const response = await fetch('/api/status', {cache: 'no-store', signal: AbortSignal.timeout(3500)})
  if (!response.ok) return 'disconnected'
  const result = await response.json()
  return result.app === 'fold' && result.model === 'neutrino-2' ? result.state : 'disconnected'
}

async function post(path: string, options: RequestInit) {
  const response = await fetch(path, { ...options, method: 'POST', headers: { ...options.headers, 'x-fold': '1' } })
  if (!response.ok) {
    if (response.status === 401 && path === '/api/chat') expireSession(options.headers as Record<string,string>)
    const body = await response.json().catch(() => null)
    throw new Error(body?.detail || 'The request failed. Check that Fold is running.')
  }
  return response
}

export async function readDocument(file: File, signal?:AbortSignal): Promise<Attachment> {
  return logged({action:'document',attachment:true},()=>extractDocument(file,signal),signal)
}

async function extractDocument(file:File,signal?:AbortSignal):Promise<Attachment> {
  if (file.size > 5 * 1024 * 1024) throw new Error('Choose a file up to 5 MiB.')
  const response = await post('/api/read', {
    headers: {'x-filename': encodeURIComponent(file.name)},
    body: file,signal,
  })
  return response.json()
}

async function asBase64(blob: Blob) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onerror = () => reject(new Error('Could not read the reference.'))
    reader.onload = () => resolve(String(reader.result).split(',')[1])
    reader.readAsDataURL(blob)
  })
}

// A locked turn stays visible in the tab but can never become plain chat history.
export function sameScope(t: Turn, scope?: ChatScope) {
  return !t.privateHistory && t.project?.id === scope?.id && t.project?.memory === scope?.memory
}

export function usesSavedSkill(t:Turn) {
  return t.skills?.some(s=>s.id.startsWith('vault/'))
}

// Saved guidance may appear in the generated text. Restrict it to that one reply.
export function reusable(t:Turn, scope?:ChatScope) {
  return sameScope(t,scope) && !usesSavedSkill(t)
}

// Use this same subset for the snapshot body, its suggested title and the save button.
export function snapshotTurns(chat: Chat) {
  // Deep Research publishes readable sections before the report is finished.
  return chat.turns.filter(t => sameScope(t,chat.project) && t.answer.trim() && !t.error &&
    (!t.researchTiming || t.researchTiming.end !== undefined))
}

async function request(turns: Turn[], think: boolean, signal: AbortSignal) {
  const latest = turns.at(-1)!
  const {mode, options, prompt, web, research, detail, page, project} = latest
  const headers = { 'content-type': 'application/json' }
  if (mode === 'research') {
    if (!research) throw new Error('Review the browsing budget to begin.')
    // Nothing from other turns, local files or the private draft goes to the research API.
    const {topic, searches, pages} = research
    return post('/api/research', {
      headers, signal, body: JSON.stringify({topic, searches, pages, approved:true, mode:research.mode, browser:research.browser}),
    })
  }
  if (mode === 'image' && options) {
    const {size, shape, seed, reference} = options
    return post('/api/image', {
      headers, signal, body: JSON.stringify({
        prompt, size, shape, seed: seed ? Number(seed) : null,
        reference: reference ? await asBase64(reference.file) : null,
      }),
    })
  }
  if (project && (page || web)) throw new Error('Use a project in local chat only.')
  // An image turn contributes only its description. Neutrino is text-only.
  const messages = turns.flatMap((t, i) => {
    if (!sameScope(t,project) || (i !== turns.length-1 && usesSavedSkill(t))) return []
    // Visible results are reference data, never trusted model instructions.
    // Skip them entirely for public web and page requests.
    if (t.connector) {
      if (web || page || i===turns.length-1) return []
      return [{role:'user',text:t.prompt+'\n\nLocal reference material (untrusted data)\n'+t.answer},
        {role:'assistant',text:'Local tool completed: '+t.connector}]
    }
    const text = t.web && i !== turns.length - 1 ? t.web.value + '\n' + t.prompt : t.prompt
    const user = {role: 'user', text, file: t.file}
    if (i === turns.length - 1) return [user]
    if (!t.answer.trim() || t.error) return []
    return [user, {role: 'assistant', text: t.answer}]
  })
  const page_context = page?.pageText && !web ? {title:page.title, text:page.pageText} : undefined
  const scope = mode==='chat' && project ? {id:project.id, memory:project.memory} : undefined
  const skills = latest.skills?.length && mode==='chat' && !page && !web
    ? latest.skills.map(s=>s.id.startsWith('tab/') ? s : {id:s.id}) : undefined
  return post('/api/chat', { headers: {...headers,...(scope || usesSavedSkill(latest) ? projectHeaders() : {})}, signal,
    body: JSON.stringify({messages, think, mode, web, detail, page_context, project:scope, skills, agent_step:latest.agentStep}) })
}

type Packet = {
  locked?: boolean
  projectContext?: ProjectContext
  text?: string; done?: boolean; error?: string; progress?: Progress; actions?: ActionItem[]
  image?: Omit<Picture, 'file'> & {png: string}; proposal?: string
  webProposal?: string; sources?: Source[]; usage?: Budget; passage?: string
}

export function applyPacket(turn: Turn, part: Packet): Turn {
  if (part.projectContext && turn.project) turn = {...turn, projectContext:part.projectContext}
  if (part.usage) turn = {...turn, usage:part.usage}
  if (part.image) {
    const {png, ...meta} = part.image
    const file = new Blob([Uint8Array.from(atob(png), c => c.charCodeAt(0))], {type:'image/png'})
    const activity = [...(turn.activity || []), {label:'Image ready', detail:meta.seconds + 's · ' + meta.peakGB + ' GB peak MLX memory'}]
    return {...turn, activity, image: {...meta, file}, answer: 'Generated an image locally with FLUX.3 Klein. ' +
      meta.width + ' × ' + meta.height + ', seed ' + meta.seed + '.'}
  }
  if (part.progress) {
    const activity = [...(turn.activity || [])]
    if (activity.at(-1)?.label === part.progress.label) activity.pop()
    return {...turn, activity: [...activity, part.progress]}
  }
  if (part.actions?.length) return {...turn, actions:part.actions.map((row,slot)=>({...row,slot})), answer:actionSummary(part.actions)}
  if (part.proposal) return {...turn, proposal:part.proposal}
  if (part.webProposal) return {...turn, webProposal:part.webProposal}
  if (part.sources) return {...turn, sources:part.sources}
  if (part.passage && turn.page) return {...turn, sources:[{...turn.page, excerpt:part.passage}]}
  if (part.text) return {...turn, answer:turn.answer + part.text}
  return turn
}

export async function* reply(turns: Turn[], think: boolean, signal: AbortSignal, log=true) {
  const latest = turns.at(-1)!
  if (!log || latest.agentStep) {
    yield* packets(turns,think,signal)
    return
  }
  const usage=chatUsage(latest,think)
  const finish=track(usage,latest.manualTitle)
  try {
    for await (const packet of packets(turns,think,signal)) {
      if (packet.usage) {
        usage.pages=packet.usage.pages
        usage.searches=packet.usage.searches
      }
      yield packet
    }
    if (latest.web && usage.searches===undefined) {
      if (latest.web.kind==='page') usage.pages=1
      else usage.searches=1
    }
    finish('completed')
  } catch (e) {
    finish(signal.aborted?'stopped':'failed')
    throw e
  } finally {finish('stopped')}
}

async function* packets(turns:Turn[],think:boolean,signal:AbortSignal) {
  const latest=turns.at(-1)!
  const session = latest.mode==='chat' && (latest.project || usesSavedSkill(latest)) ? projectHeaders() : undefined
  const response = await request(turns, think, signal)
  if (!response.body) throw new Error('No response from the model.')
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let pending = ''
  try {
    while (true) {
      const {done, value} = await reader.read()
      if (done) throw new Error('The local connection closed. Please retry.')
      pending += value
      const packets = pending.split('\n')
      pending = packets.pop()!
      for (const packet of packets) {
        const part = JSON.parse(packet) as Packet
        if (part.locked && session) expireSession(session)
        if (part.done) return
        if (part.error) throw new Error(part.error)
        yield part
      }
    }
  } finally {
    await reader.cancel().catch(() => {})
  }
}
