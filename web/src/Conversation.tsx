import { lazy, memo, Suspense, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { ArrowClockwiseIcon, BookmarkSimpleIcon, CheckIcon, CopyIcon, ImageIcon, GlobeIcon,
  DownloadSimpleIcon, FileTextIcon, BookOpenIcon, ArrowsOutSimpleIcon, BinocularsIcon,
  CaretDownIcon, FolderIcon, LockKeyIcon, PuzzlePieceIcon } from '@phosphor-icons/react'
import { usesSavedSkill, type Chat, type ResearchJob, type Source, type Turn } from './client'
import { incompleteReport, ResearchGuide, ResearchStatus } from './Research'
import { ActionItems, type ActionItem } from './ActionItems'
import { Activity, ImageResult, Preview, type Prepare } from './Pictures'
import { MissingArticle, Sources, withSources, type ReviewWeb } from './Web'
import { browserLabel, navigationNote } from './BrowserOptions'

const loadReply = () => import('./FormattedReply')
// A draft keystroke should not reparse every previous report.
const FormattedReply = memo(lazy(loadReply))

const matchLabels = {
  keyword:'Keyword match', semantic:'Semantic match', both:'Keyword and semantic match',
  preference:'Saved preference', overview:'Project overview',
}
const itemLabels = {file:'Document', chat:'Saved chat', memory:'Personal memory'}

function ProjectSources({turn}:{turn:Turn}) {
  const context=turn.projectContext
  if (!context) return null
  const {matches,semantic}=context
  const name=turn.project?.name ?? 'Project'
  if (!matches.length) return <div className="projectSources noMatches">
    <FolderIcon size={16}/>No relevant passages in <b className="truncate">{name}</b>
  </div>
  return <details className="sources projectSources">
    <summary>
      <FolderIcon size={16}/>
      <b>{matches.length} {matches.length===1 ? 'local passage':'local passages'}</b>
      <span className="truncate">{name}</span><CaretDownIcon size={13}/>
    </summary>
    <ol>{matches.map((m,i)=><li key={i} tabIndex={-1}>
      <span className="refNum">{i+1}</span>
      <div>
        <b>{m.name}</b>
        <div className="site">{itemLabels[m.kind]} · Passage {m.section} · {matchLabels[m.match]}</div>
        <p>{m.excerpt}</p>
      </div>
    </li>)}</ol>
    {!semantic && <small>Semantic search was unavailable. Fold used keyword search.</small>}
  </details>
}

function showPassage(turnId:string,index:number) {
  const sources=document.getElementById(turnId)?.querySelector<HTMLDetailsElement>('details.projectSources')
  if (!sources) return
  sources.open=true
  const row=sources.querySelectorAll('li')[index]
  row?.focus({preventScroll:true})
  row?.scrollIntoView({block:'nearest'})
}

function Copy({turn}: {turn: Turn}) {
  const [label, setLabel] = useState('Copy reply')
  useEffect(() => {
    if (label === 'Copy reply') return
    const reset = setTimeout(() => setLabel('Copy reply'), 2000)
    return () => clearTimeout(reset)
  }, [label])
  return <button className="icon" title={label} aria-label={label} onClick={async () => {
    try { await navigator.clipboard.writeText(turn.image ? turn.prompt : withSources(turn)); setLabel('Copied') }
    catch { setLabel('Select text to copy') }
  }}>{label === 'Copied' ? <CheckIcon/> : <CopyIcon/>}
    {label !== 'Copy reply' && <span className="feedback" role="status">{label}</span>}</button>
}

function download(text: string, report?: ResearchJob) {
  const url = URL.createObjectURL(new Blob([text], {type: 'text/markdown;charset=utf-8'}))
  const link = document.createElement('a')
  link.download = report?.mode==='deep' ? 'Fold Deep Research.md' : report ? 'Fold research.md' : 'Fold reply.md'
  link.href = url
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

type Props = {
  chat: Chat
  active?: string
  busy: boolean
  target?: string
  toggleSaved: (id: string) => void
  reviewActions:(turn:Turn)=>void
  draftActions:(turn:Turn)=>void
  updateActions: (id: string, actions: ActionItem[]) => void
  prepare: Prepare
  reviewWeb: ReviewWeb
  reviewBudget: (job: ResearchJob) => void
  askPage: (page: Source) => void
  expand?: () => void
  retry?: () => void
}

export function Conversation({chat, active, busy, toggleSaved, retry, target, reviewActions, draftActions, updateActions, prepare, reviewWeb, reviewBudget, askPage, expand}: Props) {
  const area = useRef<HTMLDivElement>(null)
  const follow = useRef(true)
  const openedReport = useRef<string | undefined>(undefined)
  useEffect(() => {
    if (active) void loadReply()
  }, [active])
  useLayoutEffect(() => {
    const el = area.current!
    // Keep the bottom in view when a picture loads or the composer resizes.
    const observer = new ResizeObserver(() => {
      if (follow.current) el.scrollTop = el.scrollHeight
    })
    observer.observe(el)
    observer.observe(el.firstElementChild!)
    return () => observer.disconnect()
  }, [])
  useLayoutEffect(() => {
    follow.current = !target
    if (target) document.getElementById(target)?.scrollIntoView({block: 'start'})
  }, [chat.id, target, chat.turns.length])
  useLayoutEffect(() => {
    const el = area.current!
    // Keep the opening in view. As further sections arrive, leave the
    // reader's scroll position alone, including after a jump to a heading.
    const last = chat.turns.at(-1)
    if ((last?.research || last?.web || last?.page || last?.projectContext) && last.answer) {
      // A late scroll event from the progress list must not restart auto-follow
      // when the Markdown layout or action buttons finish rendering.
      const firstDisplay = openedReport.current !== last.id
      openedReport.current = last.id
      const response = document.getElementById(last.id)?.querySelector('.response')
      const inView = response && response.getBoundingClientRect().top < el.getBoundingClientRect().bottom
      const showStart = !target && (follow.current || inView)
      follow.current = false
      if (firstDisplay && showStart) response?.scrollIntoView({block:'start'})
      return
    }
    openedReport.current = undefined
    if (follow.current) el.scrollTop = el.scrollHeight
  }, [chat.turns, active, target])
  return <div className="conversation" role="log" aria-label="Conversation" ref={area} onScroll={e => {
    const el = e.currentTarget
    follow.current = !openedReport.current && el.scrollHeight - el.scrollTop - el.clientHeight < 60
  }}>
    <div className="thread">
      {chat.turns.map((t, i) => <section key={t.id} id={t.id}>
        <div className="user">
          {t.options?.reference && <Preview file={t.options.reference.file}/>}
          {t.file && <span className="file"><FileTextIcon size={17}/><span className="truncate">{t.file.name}</span></span>}
          {t.skills?.map(s=><span className="file" key={s.id}><PuzzlePieceIcon size={17}/>
            <span className="truncate">{s.name}</span></span>)}
          {t.page && <span className="file"><FileTextIcon size={17}/>Local copy <span className="truncate">{t.page.title}</span></span>}
          {t.web && <button className="file webInput" onClick={() => reviewWeb(t.web!.value,t.prompt)}
            title={'Review again · ' + t.web.value}><GlobeIcon size={16}/><span className="truncate">
              {t.web.browser && browserLabel(t.web.browser)+' · '}{t.web.value}</span></button>}
          <div className="bubble">{t.web?.kind === 'page' ? t.prompt.replace(t.web.value, 'this page') : t.prompt}</div>
        </div>
        <div className="response">
          <img alt="Fold" className="avatar" src="/fold.png" />
          <div className="answer">
            {t.research && <ResearchStatus turn={t} active={active === t.id}/>}
            {t.activity && <Activity events={t.activity} running={active === t.id} failed={!!t.error} timing={t.researchTiming}/>}
            {t.research && active === t.id && t.activity?.at(-1)?.detail &&
              <div className="researchDetail">{t.activity.at(-1)?.detail}</div>}
            {(active === t.id || t.error) && !t.answer && (t.web || t.page) && t.sources?.[0] && <div className="sourcePreview">
              <span>{t.web?.kind === 'search' ? 'Search excerpt' : 'From the page'} · {t.sources[0].title}</span>
              <p>{t.sources[0].excerpt}</p>
            </div>}
            {!t.activity && !t.answer && active === t.id && <div className="waiting" role="status">Working locally<span/><span/><span/></div>}
            {t.actions && <ActionItems items={t.actions} onChange={items => updateActions(t.id,items)}/>}
            {!!t.actions?.length && !t.privateHistory && !active && <div className="taskShortcuts">
              <button className="outline" disabled={busy} onClick={()=>reviewActions(t)}>Review &amp; save tasks</button>
              <button className="outline" disabled={busy || !t.actions.some(a=>!a.completed)} onClick={()=>draftActions(t)}>Draft follow-up</button>
            </div>}
            {t.image && <ImageResult picture={t.image} turn={t} prepare={prepare}/>}
            {t.connector && <div className="chatToolResult"><b>Local tool · {t.connector}</b>
              <pre>{t.answer}</pre></div>}
            {!t.image && !t.actions && !t.connector && t.answer && <Suspense fallback={<div className="markdown">{t.answer}</div>}>
              {t.research && <ResearchGuide turn={t}/>}
              <div className="markdown"><FormattedReply answer={t.answer} sources={t.sources} research={!!t.research}
                passages={t.projectContext?.matches} showPassage={t.projectContext ? index=>showPassage(t.id,index) : undefined}/></div>
            </Suspense>}
            {t.projectContext && <ProjectSources turn={t}/>}
            {(t.privateHistory || usesSavedSkill(t)) && <div className="projectLocked"><LockKeyIcon size={16}/>
              {t.skillRemoved || usesSavedSkill(t) ? 'Excluded from follow-up context' : 'Project sources hidden'}</div>}
            {t.web?.browser==='navigate' && t.sources && navigationNote(t.sources.length,t.usage?.pages) &&
              <p className="navigationNote">{navigationNote(t.sources.length,t.usage?.pages)}</p>}
            {t.sources && <Sources sources={t.sources} search={!!t.research || t.web?.kind === 'search'}
              review={url => reviewWeb(url, t.web?.kind === 'search' &&
                t.prompt !== 'Answer my search using the sources.' ? t.prompt : undefined)}/>}
            {t.webProposal && <button className="proposal outline" onClick={() => reviewWeb(t.webProposal!,t.prompt)}>
              <GlobeIcon size={17}/> Review web request</button>}
            {t.proposal && <button className="proposal outline" onClick={() => prepare(t.proposal!)}>
              <ImageIcon size={17}/> Review image prompt</button>}
            {t.error && <p className="error">{t.error}</p>}
            {t.id !== active && <div className="actions">
              {t.answer && <>
                <Copy turn={t}/>
                {t.research ? <button className="reportExport" title="Download report as Markdown"
                  onClick={() => download(withSources(t), t.research)}><DownloadSimpleIcon/>
                  {incompleteReport(t) ? 'Download partial report' : 'Download report'}</button> :
                  !t.image && <button className="icon" title="Download Markdown" aria-label="Download Markdown"
                  onClick={() => download(withSources(t))}><DownloadSimpleIcon/></button>}
                <button className={'icon' + (t.saved ? ' selected' : '')} title={t.saved ? 'Unsave reply' : 'Bookmark in this tab only'}
                  aria-label={t.saved ? 'Unsave reply' : 'Save reply'} onClick={() => toggleSaved(t.id)}>
                  <BookmarkSimpleIcon weight={t.saved ? 'fill' : 'regular'}/></button>
              </>}
              {t.error && t.web && <button className="retry" onClick={() => reviewWeb(t.web!.value,t.prompt)}>
                <ArrowClockwiseIcon/>Review web request</button>}
              {t.web?.kind==='page' && !t.web.browser && t.error?.startsWith('No readable page text') &&
                <button className="retry" onClick={()=>reviewWeb(t.web!.value,t.prompt,true)}>
                  <GlobeIcon/>Review with Playwright</button>}
              <MissingArticle turn={t} review={reviewWeb}/>
              {t.sources?.length===1 && t.sources[0].pageText && !busy && <button className="retry more" onClick={() => askPage(t.sources![0])}
                title="Use the local copy without visiting the website again"><BookOpenIcon/>Ask this page</button>}
              {t.web?.kind === 'search' && !busy && <button className="retry more"
                onClick={() => reviewBudget({topic:t.web!.value, searches:2, pages:4})}>
                <BinocularsIcon/>Research further</button>}
              {i === chat.turns.length - 1 && expand && !busy && !usesSavedSkill(t) && t.mode === 'chat' && t.answer &&
                !t.error && (!t.web || (t.sources?.length===1 && t.sources[0].pageText)) && !t.webProposal && !t.proposal &&
                <button className="retry more" onClick={expand}
                  title={t.sources?.[0]?.pageText ? 'Explain in depth using the local page copy' : 'Get a more detailed local answer'}>
                  <ArrowsOutSimpleIcon/>Go deeper</button>}
              {t.research && !busy && <button className="retry" onClick={() => reviewBudget(t.research!)}>
                <ArrowClockwiseIcon/>Review budget</button>}
              {retry && !t.connector && i === chat.turns.length - 1 && !busy && !t.saved && !t.image && !t.actions && !t.web && !t.research && !t.privateHistory &&
                <button className={t.answer ? 'icon' : 'retry'} title="Retry" aria-label="Retry" onClick={retry}>
                  <ArrowClockwiseIcon/>{!t.answer && 'Retry'}</button>}
            </div>}
          </div>
        </div>
      </section>)}
    </div>
  </div>
}
