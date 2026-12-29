import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { TrayIcon, ClockCounterClockwiseIcon, ArrowUpIcon, CopyIcon, BookmarkSimpleIcon, BrainIcon, CaretDownIcon, ChatCircleIcon, FileTextIcon,
  GearSixIcon, IconContext, MagnifyingGlassIcon, PaperclipIcon, PlusIcon, ShieldCheckIcon, ImageIcon, ListChecksIcon,
  SidebarSimpleIcon, SquareIcon, SquaresFourIcon, TrashIcon, XIcon, GlobeIcon, BinocularsIcon,
  FoldersIcon, FolderPlusIcon, MicrophoneIcon, PlugsConnectedIcon, TreeStructureIcon, FlowArrowIcon, CalendarDotsIcon, PuzzlePieceIcon } from '@phosphor-icons/react'
import { type Chat, type Depth, type Source, type Turn, type State, type ImageOptions, type ResearchJob, defaults, applyPacket, newChat, readDocument, reply, sameScope, snapshotTurns, status, title } from './client'
import { ImageControls, Preview, samples } from './Pictures'
import { budget, type BudgetReview } from './contextBudget'
import type { Review } from './Commitments'
import { actionSummary, type ActionItem } from './ActionItems'
import { WebField, webRequest, webProblem } from './Web'
import { BrowserApproval } from './BrowserOptions'
import { labels, Modal, type Panel, Panels, ConnectorsPanel } from './panels'
import { Skills } from './Skills'
import type { Skill } from './skillApi'
import { savedSkill, useSkillDefaults } from './skillDefaults'
import { Conversation } from './Conversation'
import { actionPrompt, prompts } from './prompts'
import './connectors.css'
import { clearConnectors, localCandidate, planLocal, type Start } from './connectorApi'
import { ChatContextPicker } from './ChatContext'
import { lockVault, type ChatScope } from './projectApi'
import '@fontsource-variable/geist'
import './style.css'

import { useInboxCount } from './inboxApi'

const AgentInbox=lazy(()=>import('./AgentInbox'))
const Activity=lazy(()=>import('./Activity'))
const AgentMode=lazy(()=>import('./AgentMode'))

type Run = { chat: string; turn: string; controller: AbortController; project?:string; skills?:string[]; browser?:boolean }
const mobile = window.matchMedia('(max-width: 760px)')

// Keep the visible exchange, but drop the instructions and prevent an implicit replay.
function dropSkills(chat:Chat, matches:(id:string)=>boolean) {
  return {...chat, skills:chat.skills?.filter(s=>!matches(s.id)), turns:chat.turns.map(t=>
    t.skills?.some(s=>matches(s.id)) ? {...t,skills:undefined,skillRemoved:true,privateHistory:true} : t)}
}

function App() {
  const [chats, setChats] = useState<Chat[]>(() => [newChat()])
  const [id, setId] = useState(chats[0].id)
  const [target, setTarget] = useState<string>()
  const [open, setOpen] = useState(!mobile.matches)
  const unread=useInboxCount()
  const [panel, setPanel] = useState<Panel|'skills'|'agent'|'inbox'|'activity'|'browser'>()
  const [browserChoice,setBrowserChoice] = useState<'compact'|'latest'>()
  const [custom,setCustom] = useState<Skill[]>([])
  const [skillFile,setSkillFile] = useState<File>()
  const [editingDefaults,setEditingDefaults] = useState(false)
  const [researchDraft, setResearchDraft] = useState<ResearchJob>()
  const [selection,setSelection] = useState('')
  const [pending,setPending] = useState<BudgetReview>()
  const [review,setReview] = useState<Review>()
  const [removing, setRemoving] = useState('')
  const [think, setThink] = useState(false)
  const [detail, setDetail] = useState<Depth>('balanced')
  const [dark, setDark] = useState(false)
  const [scenery, setScenery] = useState(true)
  const [state, setState] = useState<State>('loading')
  const [run, setRun] = useState<Run>()
  const [connector,setConnector]=useState<Start>()
  const checking=useRef(false)
  const [reading, setReading] = useState<string>()
  const [warning, setWarning] = useState('')
  const skillDefaults = useSkillDefaults(setWarning)
  const [drag, setDrag] = useState(false)
  const [imagesInstalled, setImagesInstalled] = useState<boolean>()
  const input = useRef<HTMLTextAreaElement>(null)
  const picker = useRef<HTMLInputElement>(null)
  const chat = chats.find(c => c.id === id)!
  const home = chat.turns.length === 0
  const recent = chats.filter(c => c.turns.length || c.skills?.length || (c.draftLabel && (c.draft || c.file)))
  const active = run?.chat === id ? run.turn : undefined
  const imageMode = chat.mode === 'image'
  const web = chat.mode === 'chat' && chat.webDraft !== undefined ? webRequest(chat.webDraft,chat.webOptions) : undefined
  const localChat = chat.mode==='chat' && !web && !chat.page
  // Undefined inherits the library defaults. An empty override is an explicit opt-out.
  const selectedSkills = chat.skills ?? skillDefaults.active
  const activeSkills = localChat && selectedSkills.length ? selectedSkills : undefined
  // Action extraction uses only the submitted notes, but its output still belongs
  // to the selected project and memory scope for history, locking and saving.
  const scope = chat.mode === 'actions' || (chat.mode === 'chat' && !web && !chat.page) ? chat.project : undefined
  const lastTurn = chat.turns.at(-1)
  const canRepeat = lastTurn && sameScope(lastTurn, scope)
  const webBusy = !!run && chats.some(c => c.turns.some(t => t.id === run.turn && t.web))
  const researching = !!run && chats.some(c => c.turns.some(t => t.id === run.turn && t.research))
  const invalidWeb = !!web && (!web.value || !!webProblem(web))
  const draft = imageMode ? chat.imageDraft : chat.draft
  const emailDraft = home && chat.draftLabel==='Draft · Follow-up' && chat.mode==='chat' && !web && !chat.page
  const reference = chat.options.reference
  const seedError = imageMode && Number(chat.options.seed) > 4294967295
  const imageBusy = !!run && chats.some(c => c.turns.some(t => t.id === run.turn && t.mode === 'image'))

  useEffect(() => {
    function invalidate(e:Event) {
      // Keep visible replies separate from reusable history after a lock or source change.
      const change = (e as CustomEvent<{id:string;op:string;name?:string}>).detail
      if (!change) {
        setSkillFile(undefined)
        setPanel(p=>p==='skills' || p==='agent' || p==='activity' || p==='inbox' || p==='browser' ? undefined : p)
        if (run?.browser) run.controller.abort('Browser stopped when the vault locked.')
        if (run?.skills?.some(savedSkill)) run.controller.abort('The vault was locked. Reattach the skill to try again.')
      }
      if (!change || change.op !== 'rename') {
        setPending(undefined)
        setConnector(undefined)
        setReview(undefined)
        setSelection('')
        setPanel(p=>p==='inbox' || p==='context' || p==='review' || p==='saveProject' || p==='research' || p==='workflows' ? undefined : p)
      }
      const affected = (project?:string) => !!project && (!change || change.id === project)
      if (affected(run?.project) && change?.op !== 'rename') {
        run?.controller.abort(change ? 'The project changed. Ask again.' : 'Unlock Projects and select a project to continue.')
      }
      setChats(prev => prev.map(c => {
        if (!change) c = dropSkills(c,savedSkill)
        let project = c.project
        if (project && affected(project.id)) {
          if (!change || change.op === 'delete') project = undefined
          else if (change.op === 'rename') project = change.name ? {...project,name:change.name} : undefined
        }
        if (change?.op === 'rename') return {...c, project}
        return {...c, project, turns:c.turns.map(t => affected(t.project?.id)
          ? {...t, privateHistory:true, project:undefined, projectContext:undefined} : t)}
      }))
    }
    window.addEventListener('fold-vault-lock',invalidate)
    window.addEventListener('fold-project-change',invalidate)
    return () => {
      window.removeEventListener('fold-vault-lock',invalidate)
      window.removeEventListener('fold-project-change',invalidate)
    }
  }, [run])

  useEffect(() => {
    if (!imageMode) return
    let active = true
    let timer: ReturnType<typeof setTimeout>
    async function check() {
      const available = await fetch('/api/image/status').then(r => r.json()).then(s => s.installed).catch(() => undefined)
      if (!active) return
      setImagesInstalled(available)
      if (!available) timer = setTimeout(check, 5000)
    }
    void check()
    return () => {active = false; clearTimeout(timer)}
  }, [imageMode])

  useEffect(() => {
    let stop = false
    let timer: ReturnType<typeof setTimeout>
    async function check() {
      const current = await status().catch(() => 'disconnected' as const)
      if (!stop) {
        setState(current)
        timer = setTimeout(check, current === 'ready' ? 6000 : 1100)
      }
    }
    void check()
    const resize = () => setOpen(!mobile.matches)
    mobile.addEventListener('change', resize)
    return () => { stop = true; clearTimeout(timer); mobile.removeEventListener('change', resize) }
  }, [imageBusy])

  useEffect(() => {
    document.documentElement.dataset.theme = dark ? 'dark' : 'light'
  }, [dark])

  useEffect(() => {
    function shortcuts(e: KeyboardEvent) {
      if (panel || connector) return
      if (e.key === 'Escape' && mobile.matches && open) setOpen(false)
      if (!(e.metaKey || e.ctrlKey)) return
      if (e.key.toLowerCase() === 'k') setPanel('search')
      else if (e.key.toLowerCase() === 'o' && e.shiftKey) startNew()
      else if (e.key === ',') setPanel('settings')
      else return
      e.preventDefault()
    }
    window.addEventListener('keydown', shortcuts)
    return () => window.removeEventListener('keydown', shortcuts)
  })

  function select(chatId: string, turnId?: string) {
    setId(chatId)
    setTarget(turnId)
    setWarning('')
    if (mobile.matches) setOpen(false)
    setPanel(undefined)
  }

  function startNew(image = false) {
    const empty = chats.find(c => !c.turns.length && !c.draft && !c.imageDraft && !c.file && !c.project && !c.skills?.length)
    const next = empty ? {...empty} : newChat()
    next.project = undefined
    next.skills = undefined
    next.mode = image ? 'image' : 'chat'
    next.webDraft = undefined
    next.webOptions = undefined
    setChats(prev => [next, ...prev.filter(c => c.id !== next.id)])
    select(next.id)
    requestAnimationFrame(() => input.current?.focus())
  }

  function edit(update: Partial<Chat>) {
    if ('webDraft' in update && (!update.webDraft || !/^https:\/\//i.test(update.webDraft.trim())))
      update={...update,webOptions:undefined}
    // Only an empty composer can start a manually authored draft. Inserting a
    // workflow result, transcript or template resets its title eligibility.
    if ('draft' in update && !('manualDraft' in update)) update={...update,manualDraft:false}
    setChats(prev => prev.map(c => c.id === id ? {...c, ...update} : c))
  }

  function showSkills(file?:File, defaults=false) {
    setEditingDefaults(defaults)
    setSkillFile(file)
    setPanel('skills')
  }

  function closeSkills() {
    setSkillFile(undefined)
    setPanel(undefined)
  }

  async function applySkills(skills:Skill[]|undefined, signal:AbortSignal) {
    setWarning('')
    if (editingDefaults && skills) await skillDefaults.save(skills,signal)
    if (signal.aborted) return
    edit({skills:editingDefaults ? undefined : skills,
      ...(!editingDefaults && skills?.length ? {mode:'chat',webDraft:undefined,page:undefined} : {})})
    closeSkills()
    if (mobile.matches) setOpen(false)
    requestAnimationFrame(()=>input.current?.focus())
  }

  function forgetSkill(key:string) {
    skillDefaults.forget(key)
    if (run?.skills?.includes(key)) run.controller.abort('A skill was removed. Please ask again.')
    setChats(prev=>prev.map(c=>dropSkills(c,id=>key===id)))
    setPending(undefined)
  }

  function chooseChat(project?:ChatScope) {
    edit({project, mode:'chat', webDraft:undefined, page:undefined})
    setWarning('')
    setPanel(undefined)
    if (mobile.matches) setOpen(false)
    if (!scope || project?.id !== scope.id || panel) requestAnimationFrame(() => input.current?.focus())
  }

  function editTurn(turnId: string, update: (turn: Turn) => Turn) {
    setChats(prev => prev.map(c => c.id === id
      ? {...c, turns: c.turns.map(t => t.id === turnId ? update(t) : t)} : c))
  }

  function insert(text: string) {
    const actions = text === actionPrompt.prompt
    edit({draft: text + chat.draft, mode: actions ? 'actions' : 'chat', webDraft: actions ? undefined : chat.webDraft})
    setPanel(undefined)
    setWarning('')
    if (mobile.matches) setOpen(false)
    requestAnimationFrame(() => {
      input.current?.focus()
      input.current?.setSelectionRange(text.length, text.length)
    })
  }

  function prepare(prompt: string, options: ImageOptions = defaults) {
    edit({mode:'image', imageDraft: prompt, options, webDraft:undefined})
    setWarning('')
    requestAnimationFrame(() => input.current?.focus())
  }

  function openDraft(text:string, project?:ChatScope, label='Draft · Follow-up', mode:Chat['mode']='chat') {
    // An editable result lives in its own empty conversation. Preserve the source in the original tab session.
    const next = {...newChat(), draft:text, draftLabel:label, project,mode}
    setChats(prev=>[next,...prev.map(c=>c.id===id && !c.turns.length && (c.draft||c.file)
      ? {...c,draftLabel:c.draftLabel || 'Draft · Original notes'} : c)])
    select(next.id)
    requestAnimationFrame(()=>input.current?.focus())
  }

  function reviewItems(items:ActionItem[],title:string,revision:string,project=chat.project?.id) {
    setReview({items,title,revision,project})
    setPanel('review')
  }

  function draftTasks(items:ActionItem[],project?:{id:string;name:string}) {
    const lines=items.filter(a=>!a.completed).map(a=>
      '- ' + (a.owner ? a.owner+' · ' : '') + a.task + (a.due ? ' · '+a.due : ''))
    if (!lines.length) return
    const text='Subject: Meeting follow-up\n\nHi team,\n\nHere are the actions we agreed on.\n\n'+lines.join('\n')+'\n\nThanks,\n[Your name]'
    openDraft(text,project ? {...project,memory:chat.project?.id===project.id && chat.project.memory} : undefined)
  }

  function useLocalText(text:string, detach=false) {
    // Keep imported text in the local composer. Never inherit a public web field.
    const joined = text.trimEnd() + (chat.draft ? '\n\n' + chat.draft : '')
    if (joined.length > 24000 || imageMode) {
      const next = newChat()
      if (text.trimEnd().length > 24000) {
        next.file = {name:'Selected text.txt', text:text.trimEnd().slice(0,24000)}
        setWarning('Only the first 24,000 characters fit in chat. The original stays in its source.')
      } else next.draft = text.trimEnd()
      setChats(prev=>[next,...prev])
      setId(next.id)
    } else edit({draft:joined,mode:'chat',webDraft:undefined,page:undefined,...(detach ? {file:undefined} : {})})
    setPanel(undefined)
    if (mobile.matches) setOpen(false)
    requestAnimationFrame(()=>input.current?.focus())
  }

  function attachLocal(name:string,text:string) {
    const file={name:name.slice(0,255),text}
    if (chat.file || reading===id || imageMode || chat.page) {
      const next = {...newChat(),file}
      setChats(prev=>[next,...prev])
      select(next.id)
    } else {
      edit({mode:'chat',webDraft:undefined,file})
      select(id)
    }
    requestAnimationFrame(()=>input.current?.focus())
  }

  function reviewWeb(value?:string, question?:string, render=false) {
    // Focus only when opening or explicitly reviewing. A delayed focus on
    // each keystroke could move private instructions into the public field.
    if (value === undefined) input.current?.focus()
    else document.querySelector<HTMLInputElement>('.webField input')?.focus()
    // Keep instructions in the local textarea. Never concatenate them into
    // the public query, or overwrite a draft typed while a reply was running.
    const privateDraft = question && question.trim() !== value ? question : ''
    edit({mode:'chat', webDraft:value, webOptions:render?{browser:'render'}:undefined, draft:chat.draft || privateDraft, page:undefined})
    setWarning('')
  }

  function askPage(source: Source) {
    edit({mode:'chat', webDraft:undefined, page:source})
    setWarning('')
    requestAnimationFrame(() => input.current?.focus())
  }

  // Keep suggestions scoped to the submitted chat even if the user switches
  // context, edits a draft or opens another panel while the local API responds.
  const composer=useRef({chat, panel, run})
  composer.current={chat, panel, run}

  async function openTools(fromSend=false,file?:File) {
    if (checking.current || run || reading) return
    const goal=draft.trim()
    if (fromSend && (!localChat || emailDraft || !localCandidate(goal) || goal.startsWith('Local MCP result'))) {
      void send()
      return
    }
    const current=()=>composer.current.chat===chat && !composer.current.panel && !composer.current.run
    checking.current=true
    try {
      const start=await planLocal(goal.length<=600?goal:'',file,chat.file)
      if (!current()) return
      if (!start.plan && fromSend) {void send();return}
      setConnector({...start,fromSend})
      setWarning('')
    } catch {
      if (!current()) return
      setConnector({goal:goal.slice(0,600),fromSend,attachment:chat.file,file})
      setWarning('Tool selection was unavailable. Choose a tool or send the message as a normal chat.')
    } finally {checking.current=false}
  }

  function publishTool(goal:string,label:string,text:string) {
    if (!connector || !localChat) return
    const turn:Turn={id:crypto.randomUUID(),mode:'chat',prompt:goal || label,project:scope,
      connector:label,answer:text}
    edit({turns:[...chat.turns,turn],draft:connector.goal===draft.trim()?'':draft,
      file:connector.attachment===chat.file ? undefined : chat.file})
    setConnector(undefined)
    setWarning('')
    requestAnimationFrame(()=>input.current?.focus())
  }

  async function attach(file?: File) {
    if (!file || reading) return
    if (localChat && /\.(xlsx|png|jpe?g|eml|ics)$/i.test(file.name)) {
      if (file.size>5242880) {setWarning('Choose a file up to 5 MiB.');return}
      void openTools(false,file)
      return
    }
    if (!imageMode && /(^|\.)skill\.md$/i.test(file.name)) {
      showSkills(file)
      return
    }
    if (imageMode) {
      if (!['image/png', 'image/jpeg', 'image/webp'].includes(file.type) || file.size > 5 * 1024 * 1024) {
        setWarning('Choose a PNG, JPEG or WebP up to 5 MiB.')
        return
      }
      edit({options:{...chat.options,reference:{name:file.name, file}}})
      setWarning('')
      input.current?.focus()
      return
    }
    setReading(id)
    setWarning('')
    try {
      edit({file: await readDocument(file)})
      input.current?.focus()
    } catch (e) {
      if (localChat && /\.pdf$/i.test(file.name) && file.size<=5242880 && composer.current.chat===chat) {
        setConnector({goal:draft.trim().slice(0,600),file,plan:{tool:'read_scan'}})
      } else setWarning((e as Error).message)
    }
    finally { setReading(undefined) }
  }

  function reviewBudget(previous?: ResearchJob) {
    const field=input.current
    setSelection(!previous && field ? field.value.slice(field.selectionStart,field.selectionEnd).trim() : '')
    setResearchDraft(previous)
    if (mobile.matches) setOpen(false)
    setPanel('research')
  }

  async function send(retry = false, research?:ResearchJob, expand = false, choice?:'compact'|'latest', browserApproved=false) {
    if (run || state !== 'ready' || reading === id) return
    if (localChat && skillDefaults.restoring && !research && !retry) return
    if (!retry && !research && (invalidWeb || seedError || (imageMode && (!imagesInstalled || draft.length > 1600)))) return
    const last = chat.turns.at(-1)
    const savedPage = last?.sources?.length===1 && last.sources[0].pageText ? last.sources[0] : undefined
    const prompt = expand ? (savedPage
      ? 'Go deeper on the previous answer using this page. Explain the important details, context and limitations.'
      : 'Go deeper on the previous answer. Explain the important details and give a concrete example.') :
      draft.trim() || web?.focus || (web ? (web.kind === 'page' ? 'Summarize this page.' : 'Answer my search using the sources.')
      : !imageMode && chat.file
      ? (chat.mode === 'actions' ? actionPrompt.prompt.trim() : 'Summarize this document.') : '')
    if (!retry && !research && !prompt) return
    if ((retry || expand) && !canRepeat) {
      setWarning('The project or memory setting has changed. Send a new question with the current settings.')
      return
    }
    if (retry && (last?.web || last?.research)) return
    if (expand && (!last || web || (last.web && !savedPage) || last.research || chat.mode !== 'chat')) return
    const turn: Turn = research ? {id:crypto.randomUUID(), mode:'research', prompt:research.topic, answer:'', research,
      researchTiming:{start:performance.now()}}
      : expand ? {id:crypto.randomUUID(), mode:'chat', prompt, answer:'', detail:'detailed', page:savedPage, project:scope,
          skills:savedPage ? undefined : activeSkills}
      : retry ? {...chat.turns.at(-1)!, detail, answer: '', actions: undefined, error: undefined, activity: undefined, projectContext:undefined, proposal: undefined, webProposal: undefined}
      : {id: crypto.randomUUID(), mode:chat.mode, prompt, answer: '', web, project:scope,
          skills: activeSkills,
          detail, page: chat.mode === 'chat' && !web ? chat.page : undefined,
          file: imageMode ? undefined : chat.file, options: imageMode ? chat.options : undefined}
    const turns = [...(retry ? chat.turns.slice(0, -1) : chat.turns), turn]
    const requestTurns=turn.mode==='actions' ? [turn] : turns
    const plan=budget(requestTurns,think)
    if (plan && (!choice || plan.tooLarge)) {
      setPending({...plan,retry,expand})
      setPanel('context')
      return
    }
    if (turn.web?.browser && !browserApproved) {
      setBrowserChoice(choice)
      setPanel('browser')
      return
    }
    const inputTurns=choice==='latest' ? [turn] : plan?.compact || requestTurns
    if (choice || browserApproved) {setPending(undefined);setPanel(undefined)}
    const next: Chat = {...chat, turns}
    if (research || turn.web) next.webOptions=undefined
    if (research) {
      setPanel(undefined)
      setResearchDraft(undefined)
      next.mode = 'chat'
      next.webDraft = undefined
      next.page = undefined
      // A public research run never consumes the local draft.
    } else if (!retry && !expand && imageMode) {
      next.imageDraft = ''
      next.options = {...chat.options, reference:undefined, seed:''}
    } else if (!retry && !expand) {
      next.mode = 'chat'
      next.webDraft = undefined
      next.page = undefined
      next.draft = ''
      next.manualDraft=false
      next.file = undefined
    }
    setChats(prev => [next, ...prev.filter(c => c.id !== id)])
    setTarget(undefined)
    setWarning('')
    const controller = new AbortController()
    setRun({chat: id, turn: turn.id, controller, project:turn.project?.id, skills:turn.skills?.map(s=>s.id),
      browser:!!(turn.web?.browser || turn.research?.browser)})
    try {
      const typed=chat.manualDraft && draft.trim()===prompt && !imageMode && !expand && !retry && !research && !web
      const manualTitle=research?.topic || (typed ? prompt : undefined)
      const request=manualTitle ? [...inputTurns.slice(0,-1),{...inputTurns.at(-1)!,manualTitle}] : inputTurns
      for await (const part of reply(request, think, controller.signal)) {
        if (!controller.signal.aborted) editTurn(turn.id, t => applyPacket(t, part))
      }
    } catch (error) {
      const message = !controller.signal.aborted ? (error as Error).message
        : typeof controller.signal.reason === 'string' ? controller.signal.reason
        : research ? 'Research stopped. No further requests will run.' : 'Stopped.'
      editTurn(turn.id, t => ({...t, error: message}))
    } finally {
      if (turn.researchTiming) {
        const researchTiming = {...turn.researchTiming, end:performance.now()}
        editTurn(turn.id, t=>({...t,researchTiming}))
      }
      setRun(undefined)
    }
  }

  function clear() {
    const all = panel === 'clear'
    if (all) {
      clearConnectors()
      setCustom([])
      skillDefaults.clearTab()
      setSkillFile(undefined)
      void lockVault().catch(e=>setWarning(e.message))
    }
    if (all || run?.chat === removing) run?.controller.abort()
    const remaining = all ? [] : chats.filter(c => c.id !== removing)
    if (!remaining.length) remaining.push(newChat())
    setChats(remaining)
    if (all || removing === id) select(remaining[0].id)
    setPanel(undefined)
  }

  const hint = seedError ? 'Use a seed between 0 and 4294967295.'
    : imageMode && draft.length > 1600 ? 'Shorten the image description to 1,600 characters.'
    : state === 'error' ? 'Model unavailable. Stop Fold and run Setup.command to check the installation.'
    : state === 'disconnected' ? 'Connection lost. Open Start Fold.command to reconnect.'
    : imageMode && imagesInstalled === false ? 'Run Install Images.command to install FLUX.3 on this Mac.'
    : state === 'loading' ? 'Loading Neutrino-2 on this Mac…'
    : (imageBusy || state === 'rendering') ? 'Chat will resume when the image finishes rendering.'
    : run && !active ? 'Finishing another chat. You can send your message when it’s done.'
    : localChat && skillDefaults.restoring ? 'Restoring skill defaults…'
    : localChat && skillDefaults.limited && !chat.skills ? 'Some defaults could not be combined. Review the active skills in the sidebar.'
    : ''

  return <div className={'app' + (open ? ' open' : '')}>
    {open && <>
      <button className="backdrop" tabIndex={-1} aria-label="Close menu" onClick={() => setOpen(false)} />
      <aside aria-label="Sidebar">
        <div className="brand">
          <img alt="" src="/fold.png"/><span>Fold</span>
          <button title="Close sidebar" className="icon" aria-label="Close sidebar" onClick={() => setOpen(false)}>
            <SidebarSimpleIcon size={20}/></button>
        </div>
        <nav>
          <button className="newChat" onClick={() => startNew()}><PlusIcon weight="bold"/>New chat<kbd>⇧ ⌘ O</kbd></button>
          <button onClick={() => setPanel('agent')}><TreeStructureIcon/>Agent mode</button>
          <button onClick={()=>setPanel('inbox')} aria-label="Agent Inbox"><TrayIcon/>Agent Inbox{unread>0 && <span className="defaultSkillCount" title={unread+' unread'}>{unread}</span>}</button>
          <button onClick={() => setPanel('projects')}><FoldersIcon/>Projects</button>
          <button onClick={() => reviewBudget()}><BinocularsIcon/>Research</button>
          <button className={home && imageMode ? 'selected' : ''} onClick={() => startNew(true)}><ImageIcon/>Create image</button>
          <button onClick={() => setPanel('workflows')}><FlowArrowIcon/>Workflows</button>
          <button onClick={() => setPanel('voice')}><MicrophoneIcon/>Voice</button>
          <button onClick={() => setPanel('schedules')}><CalendarDotsIcon/>Schedules</button>
          <button onClick={() => setPanel('connectors')}><PlugsConnectedIcon/>Connectors</button>
          <div className="navRule"/>
          <button onClick={() => setPanel('search')}><MagnifyingGlassIcon/>Search chats<kbd>⌘ K</kbd></button>
          <button onClick={() => setPanel('prompts')}><SquaresFourIcon/>Prompt library</button>
          <button onClick={() => showSkills(undefined,true)} disabled={skillDefaults.restoring} title="Manage default skills">
            <PuzzlePieceIcon/>Skills{skillDefaults.active.length>0 && <span className="defaultSkillCount" aria-hidden="true">{skillDefaults.active.length}</span>}
          </button>
          <button onClick={() => setPanel('saved')}><BookmarkSimpleIcon/>Saved replies</button>
          <button onClick={()=>setPanel('activity')}><ClockCounterClockwiseIcon/>Activity log</button>
        </nav>
        <h3>Recent chats</h3>
        <div className="recent">
          {!recent.length && <div className="empty">Your chats will appear here.</div>}
          {recent.map(c => <div key={c.id} className={'recentRow' + (c.id === id ? ' current' : '')}>
            <button onClick={() => select(c.id)} title={title(c)}>{c.turns[0]?.research ? <BinocularsIcon size={17}/> :
              c.turns[0]?.mode === 'image' ? <ImageIcon size={17}/> : <ChatCircleIcon size={17}/>}
              <span className="truncate">{title(c)}</span></button>
            <button className="icon remove" aria-label="Delete chat" title="Delete chat"
              onClick={() => {setRemoving(c.id); setPanel('remove')}}><TrashIcon size={16}/></button>
          </div>)}
        </div>
        <div className="sidebarEnd">
          <button onClick={() => setPanel('settings')}><GearSixIcon/>Settings<kbd>⌘ ,</kbd></button>
        </div>
      </aside>
    </>}
    <main className={home ? 'home' : 'chat'}>
      <header>
        {!open && <button className="icon" aria-label="Open sidebar" title="Open sidebar"
          onClick={() => setOpen(true)}><SidebarSimpleIcon size={21}/></button>}
        <button className="model" title={imageMode ? 'Local image model' : labels[state]} onClick={() => setPanel(imageMode ? 'flux' : 'model')}>
          <i className={imageMode && !imagesInstalled ? 'loading' : state}/>{imageMode ? 'FLUX.3 Klein' : 'Neutrino-2'}
          {!imageMode && <span className="depthHint">{detail}</span>}<CaretDownIcon size={14} weight="bold"/>
        </button>
        {!home && snapshotTurns(chat).length>0 && <button className="icon saveProject" title="Save chat to a project"
          aria-label="Save chat to a project" onClick={()=>setPanel('saveProject')}><FolderPlusIcon/></button>}
        <button className={'privacy' + (web || webBusy || researching ? ' webOn' : '')} onClick={() => setPanel('privacy')}>
          {researching ? <><BinocularsIcon size={18}/>Researching</> :
           web || webBusy ? <><GlobeIcon size={18}/>{webBusy ? 'Using web' : 'Web for one turn'}</> :
            <><ShieldCheckIcon size={18}/>On device</>}</button>
      </header>
      {home && scenery && <div className="landscape" aria-hidden="true"/>}
      {!home && <Conversation chat={chat} active={active} busy={!!run} target={target}
        prepare={prepare} reviewWeb={reviewWeb} reviewBudget={reviewBudget} askPage={askPage}
        expand={canRepeat && !web && !chat.page && chat.mode === 'chat' ? () => void send(false, undefined, true) : undefined}
        reviewActions={t=>reviewItems(t.actions!,t.file?.name||'Meeting notes',t.id,t.project?.id)}
        draftActions={t=>draftTasks(t.actions!,t.project)}
        updateActions={(turnId,actions) => editTurn(turnId, t => ({...t,actions,answer:actionSummary(actions)}))}
        toggleSaved={turnId => editTurn(turnId, t => ({...t, saved: !t.saved}))}
        retry={canRepeat ? () => void send(true) : undefined} />}
      <div className="workspace">
        <div className="center">
          {emailDraft && <div className="draftHeading">
            <div><h2>Meeting follow-up</h2><small>Edit here or ask Fold to revise. Nothing is sent.</small></div>
            <button type="button" className="outline" disabled={!draft.trim()} onClick={async()=>{
              try {await navigator.clipboard.writeText(draft); setWarning('Email copied.')}
              catch {input.current?.select(); setWarning('The draft is selected. Press ⌘C to copy it.')}
            }}><CopyIcon size={16}/>Copy email</button>
          </div>}
          {home && !emailDraft && <div className="greeting">
            <img className="bird" src="/fold.png" alt=""/>
            <h1>{imageMode ? 'What would you like to create?' : 'How can I help today?'}</h1>
          </div>}
          <div className={'composer' + (drag ? ' drag' : '')}
            onDragOver={e => { if (e.dataTransfer.types.includes('Files')) {e.preventDefault(); setDrag(true)} }}
            onDragLeave={e => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setDrag(false) }}
            onDrop={e => {
              e.preventDefault()
              setDrag(false)
              if (e.dataTransfer.files.length > 1) setWarning('Attach one file per message.')
              else void attach(e.dataTransfer.files[0])
            }}>
            {web && <WebField draft={chat.webDraft!} options={chat.webOptions} change={webOptions=>edit({webOptions})}
              setDraft={v => v === undefined ? reviewWeb() : edit({webDraft:v})} submit={() => void send()}/>}
            {!web && chat.mode === 'chat' && chat.page && <div className="file cachedPage" title="Using the page text already in this tab">
              <FileTextIcon size={17}/><b>Local copy</b><span className="truncate">{chat.page.title}</span>
              <button aria-label="Remove page" onClick={() => edit({page:undefined})}><XIcon size={15}/></button>
            </div>}
            {chat.mode !== 'chat' && <div className="modeBar">
              <button onClick={() => {edit({mode:'chat'});setWarning('')}} aria-label="Return to chat">
                {imageMode ? <ImageIcon size={16}/> : <ListChecksIcon size={16}/>}
                {imageMode ? 'Image' : 'Action items'}<XIcon size={14}/></button>
              {imageMode && <span>{draft.length} / 1600</span>}
            </div>}
            {imageMode && reference && <div className="file">
              <Preview file={reference.file}/><span className="truncate">{reference.name}</span>
              <button aria-label="Remove reference" onClick={() => edit({options:{...chat.options,reference:undefined}})}><XIcon size={15}/></button>
            </div>}
            {activeSkills && <div className="attachedSkills" role="group" aria-label="Active skills">
              {activeSkills.map(s=><span className="file" key={s.id} title={chat.skills ? 'Active in this chat' : 'Default skill'}>
                <PuzzlePieceIcon size={16}/><span className="truncate">{s.name}</span>
                <button aria-label={'Remove skill '+s.name} title="Turn off for this chat"
                  onClick={()=>edit({skills:activeSkills.filter(x=>x.id!==s.id)})}>
                  <XIcon size={14}/></button>
              </span>)}
            </div>}
            {!imageMode && (chat.file || reading === id) && <div className="file"><FileTextIcon size={17}/>
              <span className="truncate">{reading === id ? 'Reading locally…' : chat.file?.name}</span>
              {chat.file && <button aria-label="Remove attachment" onClick={() => edit({file:undefined})}><XIcon size={14}/></button>}
            </div>}
            <textarea ref={input} aria-label={imageMode ? 'Image prompt' : 'Message Fold'} rows={2} placeholder={drag ? 'Drop your file here'
                : imageMode ? (reference ? 'Describe your edits…' : 'Describe the subject, setting, lighting and style…')
                : chat.mode === 'actions' ? 'Paste your notes or attach a document…'
                : web ? 'Optional instructions for Fold, kept on this Mac…'
                : chat.page ? 'Ask about this page without going online…'
                : chat.file ? 'Ask about this file, or send to summarize…' : home ? 'Ask Fold anything…' : 'Ask a follow-up…'}
              value={draft} maxLength={imageMode ? 1600 : 24000} spellCheck={false} autoCorrect="off" autoComplete="off"
              onChange={e => {edit(imageMode ? {imageDraft:e.target.value} : {draft:e.target.value,manualDraft:!chat.draft||!!chat.manualDraft}); setWarning('')}}
              onKeyDown={e => {
                if (e.key === 'Enter' && (!emailDraft || e.metaKey || e.ctrlKey) && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault()
                  void openTools(true)
                }
              }}/>
            <div className={'toolRow' + (chat.mode === 'chat' ? ' chatTools' : '')}>
              <input ref={picker} type="file" accept={imageMode ? 'image/png,image/jpeg,image/webp' : localChat ? '.txt,.md,.csv,.pdf,.docx,.xlsx,.jpg,.jpeg,.png,.ics,.eml' : '.txt,.md,.csv,.pdf,.docx'} hidden
                onChange={e => { void attach(e.target.files?.[0]); e.target.value = '' }}/>
              {imageMode ? <ImageControls options={chat.options} change={options => edit({options})} pick={() => picker.current?.click()}/> : <>
              <button className="tool" title="Attach a document, spreadsheet, scan or export · Up to 5 MiB"
                disabled={!!reading} onClick={() => picker.current?.click()}><PaperclipIcon/>Attach</button>
              {localChat && <button className="tool" title="Choose skills for this chat" aria-label="Choose skills"
                disabled={skillDefaults.restoring} aria-pressed={!!activeSkills} onClick={()=>showSkills()}><PuzzlePieceIcon/>Skills</button>}
              {localChat && <button className="tool" aria-label="Local tools" title="Use a local connector with this message"
                disabled={!!run || !!reading} onClick={()=>void openTools()}><PlugsConnectedIcon/>Tools</button>}
              <button className="tool" title="Spend more time on complex requests" aria-pressed={think}
                onClick={() => setThink(!think)}><BrainIcon/>Think</button>
              {chat.mode === 'chat' && !web && !chat.page && <ChatContextPicker key={id} value={scope}
                disabled={!!run} onChange={chooseChat} openProjects={() => setPanel('projects')}/>}
              {chat.mode === 'chat' && <button className="tool" title="Search the web or read a public page for one message"
                aria-pressed={!!web} onClick={() => reviewWeb(web ? undefined : '')}><GlobeIcon/>Web</button>}
              {chat.mode === 'chat' && !web && <button className="tool" title="Plan a cited report and approve a browsing budget"
                aria-label="Research topic" onClick={() => reviewBudget()}>
                <BinocularsIcon/>Research</button>}
              <button className="tool" title="Create an image with FLUX.3 Klein" onClick={() => prepare(chat.imageDraft || chat.draft, chat.options)}>
                <ImageIcon/>Image</button>
              <button className="icon micTool" aria-label="Record or transcribe audio" title="Voice" onClick={()=>setPanel('voice')}>
                <MicrophoneIcon/></button>
              </>}
              {active
                ? <button className="send" title="Stop" aria-label="Stop" onClick={() => run?.controller.abort()}>
                    <SquareIcon size={15} weight="fill" /></button>
                : <button className="send" title={imageMode ? 'Generate image' : 'Send message'} aria-label={imageMode ? 'Generate image' : 'Send message'} onClick={() => void openTools(true)}
                    disabled={!!run || state !== 'ready' || reading === id || (localChat && skillDefaults.restoring) || (imageMode ? !imagesInstalled || !draft.trim() || seedError || draft.length > 1600 : web ? invalidWeb : !draft.trim() && !chat.file)}>
                    <ArrowUpIcon weight="bold" size={21}/></button>}
            </div>
          </div>
          {(hint || warning) && <div role="status" className="notice">{warning || hint}
            {warning && <button aria-label="Dismiss" onClick={() => setWarning('')}><XIcon size={15}/></button>}
          </div>}
          {home && imageMode && <div className="shortcuts imageSamples">
            {samples.map(s => <button key={s.label} onClick={() => prepare(s.prompt, {...chat.options,shape:s.label === 'Product photo' ? 'square' : 'landscape'})}>
              {s.label}</button>)}
          </div>}
          {home && !imageMode && !emailDraft && <div className="shortcuts">
            <button onClick={()=>openDraft(actionPrompt.prompt+'Anika will share the final floor plan by Tuesday. Jacob will confirm the movers and book the freight elevator by Friday. The team has yet to choose an entrance.',undefined,'Draft · Office move','actions')}><ListChecksIcon size={17}/>Try a meeting</button>
            {prompts.filter(p=>p.label!=='Rewrite').slice(0, 3).map(p => <button key={p.label} onClick={() => insert(p.prompt)}>
              <p.icon size={17}/>{p.label}</button>)}
          </div>}
        </div>
      </div>
    </main>
    {connector && <Modal heading="Local tools" close={()=>setConnector(undefined)} wide>
      <Suspense fallback={<p role="status">Opening local tools…</p>}>
      <ConnectorsPanel start={connector} close={()=>setConnector(undefined)} publish={publishTool}
        sendNormally={connector.fromSend?()=>{setConnector(undefined);void send()}:undefined}
        insert={text=>{setConnector(undefined);useLocalText(text,true)}}/>
      </Suspense>
    </Modal>}
    {panel==='skills' && <Modal heading="Skills" close={closeSkills} wide>
      <Skills selected={editingDefaults ? skillDefaults.active : selectedSkills} custom={custom} file={skillFile} apply={applySkills}
        defaults={editingDefaults} overridden={chat.skills!==undefined}
        setCustom={setCustom} forget={forgetSkill} close={closeSkills}
        projects={()=>{setSkillFile(undefined);setPanel('projects')}}/>
    </Modal>}
    {panel==='agent' && <Suspense fallback={<Modal heading="Agent mode" close={()=>setPanel(undefined)} wide><p role="status">Opening editor…</p></Modal>}>
      <AgentMode draft={localChat && !scope ? chat.draft : ''} custom={custom} defaults={selectedSkills}
        busy={!!run} close={()=>setPanel(undefined)} openDraft={text=>openDraft(text,undefined,'Draft · Agent mode')}/>
    </Suspense>}
    {(panel==='inbox'||panel==='activity') && <Modal heading={panel==='inbox'?'Agent Inbox':'Activity log'} wide close={()=>setPanel(undefined)}>
      <Suspense fallback={<p role="status">Opening…</p>}>
        {panel==='inbox'?<AgentInbox/>:<Activity close={()=>setPanel(undefined)}/>}
      </Suspense>
    </Modal>}
    {panel==='browser' && web?.browser && <Modal heading="Review browser access" close={()=>setPanel(undefined)} wide={false}>
      <BrowserApproval job={web} disabled={invalidWeb || !!run || reading===id || state!=='ready'}
        approve={()=>void send(false,undefined,false,browserChoice,true)} cancel={()=>setPanel(undefined)}/>
    </Modal>}
    {panel && panel!=='skills' && panel!=='agent' && panel!=='activity' && panel!=='inbox' && panel!=='browser' && <Panels key={panel} {...{panel, select, insert, state, think, setThink, detail, setDetail, dark, setDark, scenery, setScenery}}
      pending={pending} confirmContext={choice=>pending && void send(pending.retry,undefined,pending.expand,choice)}
      selection={selection} review={review} reviewItems={reviewItems} draftTasks={draftTasks}
      openDraft={(text,actions)=>openDraft(text,chat.project,actions?'Draft · Transcript':'Draft · Workflow',actions?'actions':'chat')}
      current={chat} chooseChat={chooseChat} insertLocal={useLocalText} attachLocal={attachLocal}
      researchDraft={researchDraft} approveResearch={job => void send(false, job)} busy={!!run || reading === id}
      chats={recent} dismiss={() => {setPending(undefined); setReview(undefined); setSelection(''); setResearchDraft(undefined); setPanel(undefined)}} clear={() => setPanel('clear')} confirm={clear}/>}
  </div>
}

createRoot(document.getElementById('root')!).render(
  <IconContext.Provider value={{ size: 19, weight: 'regular' }}><App/></IconContext.Provider>
)
