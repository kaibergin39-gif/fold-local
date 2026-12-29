import { lazy, Suspense, useEffect, useRef, useState, type ReactNode } from 'react'
import { ArrowUpRightIcon, BookmarkSimpleIcon, BrainIcon, ChatCircleIcon, CheckIcon, CpuIcon,
  ImageIcon, LightningIcon, MagnifyingGlassIcon, MoonIcon, MountainsIcon, ShieldCheckIcon, SunIcon,
  TrashIcon, XIcon } from '@phosphor-icons/react'
import { type Chat, type Depth, type ResearchJob, type State, snapshotTurns, title } from './client'
import type { BudgetReview } from './contextBudget'
import type { Review } from './Commitments'
import type { ActionItem } from './ActionItems'
import { ResearchApproval } from './Research'
import { actionPrompt, prompts } from './prompts'
import type { WorkspaceTarget } from './Projects'
import { conversationText, type ChatScope } from './projectApi'
export const ConnectorsPanel=lazy(()=>import('./Connectors').then(m=>({default:m.ConnectorsPanel})))

const ProjectsPanel=lazy(()=>import('./Projects').then(m=>({default:m.ProjectsPanel})))
const WorkflowsPanel=lazy(()=>import('./Workflows').then(m=>({default:m.WorkflowsPanel})))
const VoicePanel=lazy(()=>import('./Voice').then(m=>({default:m.VoicePanel})))

const panelTitles = {
  context:'Review chat context', review:'Review commitments', projects:'Projects', schedules:'Schedules', saveProject:'Save chat to a project',
  workflows:'Workflows', connectors:'Connectors', voice:'Voice',
  search: 'Search chats', saved: 'Saved replies', prompts: 'Prompt library',
  settings: 'Settings', privacy: 'On-device privacy', model: 'Local model',
  flux: 'Image generation', research: 'Research',
  clear: 'Clear this session?', remove: 'Delete chat?',
}
export type Panel = keyof typeof panelTitles

export const labels = {
  loading: 'Loading model', ready: 'Running locally', error: 'Model unavailable', disconnected: 'Disconnected', rendering: 'Rendering locally',
}

interface Props {
  chooseChat: (scope:ChatScope) => void
  workspaceTarget?:WorkspaceTarget
  pending?:BudgetReview
  confirmContext:(choice:'compact'|'latest')=>void
  selection?:string
  review?:Review
  reviewItems:(items:ActionItem[], source:string, revision:string)=>void
  draftTasks:(items:ActionItem[],project:{id:string,name:string})=>void
  openDraft:(text:string,actions?:boolean)=>void
  panel: Panel
  busy: boolean
  researchDraft?: ResearchJob
  approveResearch: (job:ResearchJob) => void
  dismiss: () => void
  chats: Chat[]
  select: (id: string, turnId?: string) => void
  insert: (text: string) => void
  insertLocal: (text: string) => void
  attachLocal: (name:string, text:string)=>void
  current: Chat
  state: State
  think: boolean
  setThink: (v: boolean) => void
  detail: Depth
  setDetail: (v: Depth) => void
  dark: boolean
  setDark: (v: boolean) => void
  scenery: boolean
  setScenery: (v: boolean) => void
  clear: () => void
  confirm: () => void
}

export function Modal({heading, close, children,wide}: {heading: string; close: () => void; children: ReactNode;wide:boolean}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const modal = ref.current!
    modal.showModal()
    modal.querySelector<HTMLElement>('input, textarea')?.focus()
    return () => modal.close()
  }, [])
  return <dialog ref={ref} className={wide?'wide':''} aria-label={heading} onCancel={close}
    onKeyDown={e => {
      if (e.key === 'Escape') {
        e.preventDefault()
        e.stopPropagation()
        close()
      }
    }}
    onClick={e => { if (e.target === e.currentTarget) close() }}>
    <div className="dialogBody">
      <div className="dialogHead">
        <h2>{heading}</h2>
        <button className="icon" aria-label="Close dialog" onClick={close}><XIcon /></button>
      </div>
      {children}
    </div>
  </dialog>
}

export function Panels({panel, workspaceTarget, dismiss, chats, select, insert, state, think, setThink, detail, setDetail, dark, setDark, researchDraft, approveResearch, busy,
  scenery, setScenery, clear, confirm, current, insertLocal, attachLocal, chooseChat, review, reviewItems, draftTasks, openDraft, selection, pending, confirmContext}: Props) {
  const [query, setQuery] = useState('')
  const depth = <div className="depthChoice">
    <b>Answer depth</b>
    <div role="group" aria-label="Answer depth" className="segmented">
      {(['brief','balanced','detailed'] as const).map(d =>
        <button key={d} aria-pressed={detail === d} onClick={() => setDetail(d)}>
          {d[0].toUpperCase()+d.slice(1)}
        </button>)}
    </div>
    <small>{detail === 'brief' ? 'Focus on the essentials.' : detail === 'detailed'
      ? 'Explore context, trade-offs and examples in depth.'
      : 'Explain open-ended questions fully and keep simple answers short.'}</small>
  </div>
  const saved = chats.flatMap(chat => chat.turns.filter(t => t.saved).map(t => ({chat, t})))
  const matching = chats.filter(chat => chat.turns.some(t =>
    [t.prompt, t.answer, t.file?.name].some(s => s?.toLowerCase().includes(query.trim().toLowerCase()))))

  const snapshot = {...current,turns:snapshotTurns(current)}
  const project=['projects','schedules','saveProject','review'].includes(panel)
  return <Modal heading={panelTitles[panel]} close={dismiss} wide={project || ['voice','workflows','connectors'].includes(panel)}>
    {panel==='context' && pending && <>
      <p>This request would use about <b>{pending.estimated.toLocaleString()} tokens</b>. Fold allows about {pending.available.toLocaleString()} for the conversation and keeps {pending.reserve.toLocaleString()} for your reply. There’s also a 64,000 character limit and room for 50 earlier exchanges.</p>
      {pending.tooLarge ? <p>Shorten the latest message, split the attachment or remove a skill. Your original stays in this tab.</p> : <>
        <p>Your latest message and attachment stay intact. {pending.omitted>0 && <>Fold will leave out {pending.omitted} older {pending.omitted===1?'exchange':'exchanges'}. </>}
        {pending.excerpts.length>0 && 'Older files will use these excerpts. Counts and summaries may be incomplete. '}The originals stay in this tab.</p>
        {pending.excerpts.map((file,i)=><details key={i} className="excerptPreview"><summary>{file.name}</summary>{file.text}</details>)}
      </>}
      <div className="confirm draftActions">
        <button className="outline" onClick={dismiss}>{pending.tooLarge?'Back to draft':'Cancel'}</button>
        {!pending.tooLarge && <>
          <button className="outline" disabled={busy} onClick={()=>confirmContext('latest')}>Send latest only</button>
          {pending.compact.length>1 && <button className="outline" disabled={busy} onClick={()=>confirmContext('compact')}>
            {pending.excerpts.length?'Send with excerpts':'Send shorter history'}</button>}
        </>}
      </div>
    </>}
    <Suspense fallback={<p role="status">Opening…</p>}>
      {project && <ProjectsPanel initial={panel==='schedules'?'schedule':panel==='saveProject'?'save':'library'}
        workspaceTarget={panel==='projects'||panel==='schedules'?workspaceTarget:undefined}
        chooseChat={busy ? undefined : chooseChat} chatName={title(snapshot)} chatText={conversationText(snapshot)}
        chatScope={current.project} review={panel==='review'?review:undefined} onDraft={draftTasks} insert={insertLocal} attach={attachLocal}/>}
      {panel==='workflows' && <WorkflowsPanel initial={current.draft || current.file?.text || ''} insert={openDraft} onReview={reviewItems} close={dismiss}/>}
      {panel==='voice' && <VoicePanel actions={text=>openDraft(actionPrompt.prompt+text,true)} actionLimit={24000-actionPrompt.prompt.length} capacity={Math.max(0,24000-current.draft.length-2)} insert={insertLocal} close={dismiss}/>}
      {panel==='connectors' && <ConnectorsPanel insert={insertLocal} close={dismiss}/>}
    </Suspense>
    {panel === 'research' && <ResearchApproval draft={researchDraft} selection={selection} disabled={busy || state !== 'ready'}
      approve={approveResearch} cancel={dismiss}/>}
    {panel === 'search' && <>
      <label className="searchbox"><MagnifyingGlassIcon /><input placeholder="Search in this tab" type="search"
        aria-label="Search in this tab" value={query} onChange={e => setQuery(e.target.value)} /></label>
      <div className="options">
        {!matching.length && <p>{query ? 'No matching chats.' : 'Your conversations will appear here.'}</p>}
        {matching.map(chat => <button key={chat.id} onClick={() => select(chat.id)}>
          <ChatCircleIcon /><span className="truncate">{title(chat)}</span>
        </button>)}
      </div>
    </>}
    {panel === 'saved' && <div className="options">
      {saved.length > 0 && <p>These bookmarks clear when you refresh or close this tab. Download a reply to keep a copy.</p>}
      {!saved.length && <p>Use the bookmark below a reply to keep it here until you refresh or close this tab.</p>}
      {saved.map(({chat, t}) => <button key={t.id} onClick={() => select(chat.id, t.id)}>
        <BookmarkSimpleIcon weight="fill" /><span><b>{title(chat)}</b><small>{t.answer.slice(0, 130)}</small></span>
      </button>)}
    </div>}
    {panel === 'prompts' && <div className="options">
      {prompts.map(p => <button key={p.label} onClick={() => insert(p.prompt)}>
        <p.icon /><span><b>{p.label}</b><small>{p.prompt.trim()}</small></span><ArrowUpRightIcon size={16}/>
      </button>)}
    </div>}
    {panel === 'model' && <>
      <div className="detail"><CpuIcon size={26} /><span><b>Neutrino-2</b><small>Fermion Research · 32K context</small></span>
        <span className="inlineStatus"><i className={state}/>{labels[state]}</span></div>
      {depth}
      <p>Choose how much time Fold spends on reasoning.</p>
      <div className="options">
        <button aria-pressed={!think} onClick={() => {setThink(false); dismiss()}}>
          <LightningIcon /><span><b>Quick</b><small>Direct replies for everyday writing.</small></span>{!think && <CheckIcon/>}
        </button>
        <button aria-pressed={think} onClick={() => {setThink(true); dismiss()}}>
          <BrainIcon /><span><b>Think</b><small>Allow more time for planning and analysis.</small></span>{think && <CheckIcon/>}
        </button>
      </div>
    </>}
    {panel === 'flux' && <>
      <div className="detail"><ImageIcon size={26}/><span><b>FLUX.3 Image Klein</b>
        <small>6-bit · MLX · 16 steps · Low-memory mode</small></span></div>
      <p>Describe a subject, setting, lighting and style. Add one PNG, JPEG or WebP reference to guide an edit. A small image is fastest.</p>
      <p>Fold pauses chat while rendering on your Mac. Use the same seed and settings to repeat a composition.</p>
      <p>Review AI-generated images before sharing. Commercial use is subject to the FLUX Kommunity License.</p>
    </>}
    {panel === 'privacy' && <>
      <div className="detail"><ShieldCheckIcon size={25}/><span><b>Local processing</b>
        <small>Neutrino-2 and FLUX.3 run on this Mac. Fold has no cloud fallback.</small></span></div>
      <p><b>Chats and saved replies</b> stay in this tab’s memory. Refresh or close the tab to clear them. The model may keep recent context in memory until you stop Fold.</p>
      <p><b>Skills</b> stay active across local replies. Your browser remembers the IDs of built-in defaults. Imported instructions stay in the tab unless you save them to the vault. Encrypted defaults return on unlock. Only enable skills you trust with your chat and documents.</p>
      <p><b>Projects</b> stores selected text and search vectors in encrypted files. Choose a project in chat to use its files and optional personal memory. Web and Research skip project context. Lock removes source cards and stops scheduled work. Existing replies remain in this tab until cleared.</p>
      <p><b>Voice</b> uses local Whisper. Recording starts only when you choose it. Get permission from everyone first.</p>
      <p><b>Connectors</b> run approved tools on selected data. Mac imports need separate permission. Optional Crossref and GitHub lookups send the identifiers and searches shown in the review. Those services see your IP address. Microsoft 365 is disabled.</p>
      <p><b>Web</b> is off by default. For one message, send a search to Mwmbl or a link to a public HTTPS site. The service sees your IP address. Keep sensitive data and private links out of the web field. The rest of the chat and your files stay on this Mac.</p>
      <p>Search returns excerpts. Select <b>Read in Fold</b> to review a page request. <b>Ask this page</b> reuses the article text in this tab without another visit. Opening a source link visits the site in your browser.</p>
      <p><b>Page reader</b> defaults to text only. Playwright can load scripts, styles and data from the same origin in a temporary browser. Agent Browser can also follow relevant links based on your public goal or research topic. These modes need approval for each run and cannot use your signed-in profile.</p>
      <p><b>Research</b> can run multiple searches and open public results after you approve a budget. Only the topic goes into planning. Mwmbl sees the generated queries and visited sites see your IP address. Each new run needs approval.</p>
      <p><b>Attachments</b> are read locally. Fold includes extracted text in the conversation. It cannot open other files or send email.</p>
      <p><b>Images</b> stay in this tab. The image model receives only the description and optional reference. Chat sees the description. Any copies or downloads you make are separate from Fold.</p>
    </>}
    {panel === 'settings' && <>
      {depth}
      <div className="settingsRow">{dark ? <MoonIcon/> : <SunIcon/>}Appearance
        <span className="segmented">
          <button aria-pressed={!dark} onClick={() => setDark(false)}>Light</button>
          <button aria-pressed={dark} onClick={() => setDark(true)}>Dark</button>
        </span>
      </div>
      <div className="settingsRow"><MountainsIcon/>Mountain background
        <button role="switch" aria-label="Mountain background" aria-checked={scenery} className="switch"
          onClick={() => setScenery(!scenery)}><span/></button>
      </div>
      <p>Chats and bookmarks reset when the tab closes. Built-in skill defaults stay in this browser. Your vault keeps projects, schedules and encrypted skills.</p>
      <button className="dangerLink" onClick={clear}><TrashIcon />Clear session</button>
    </>}
    {(panel === 'clear' || panel === 'remove') && <>
      <p>{panel === 'clear'
        ? 'This clears chats, drafts, attachments, tab skills, bookmarks and connector permissions in this tab. It locks your open vault. Built-in defaults and encrypted data remain saved.'
        : 'This removes the chat, its attached text and any saved replies from this tab.'} This cannot be undone.</p>
      <div className="confirm">
        <button className="outline" onClick={dismiss}>Cancel</button>
        <button className="danger" onClick={confirm}>{panel === 'clear' ? 'Clear session' : 'Delete chat'}</button>
      </div>
    </>}
  </Modal>
}
