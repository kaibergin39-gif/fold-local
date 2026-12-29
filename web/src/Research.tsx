import { memo, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { ArrowUpRightIcon, BinocularsIcon, BookOpenIcon, FileTextIcon, GlobeIcon, MagnifyingGlassIcon, MinusIcon, PlusIcon, XIcon } from '@phosphor-icons/react'
import type { BrowserMode, Budget, ResearchJob, Source, Turn } from './client'
import { BrowserPicker, browserLabel } from './BrowserOptions'
import './research.css'

const presets = [
  {name:'Quick', searches:1, pages:2},
  {name:'Standard', searches:2, pages:4},
  {name:'Max', searches:4, pages:8},
]

function Limit({name, value, min, max, set}: {
  name:string; value:number; min:number; max:number; set:(v:number)=>void
}) {
  return <div className="researchLimit">
    {min ? <MagnifyingGlassIcon size={17}/> : <BookOpenIcon size={17}/>}
    <span>{name}</span>
    <button aria-label={'Decrease ' + name.toLowerCase()} disabled={value <= min} onClick={() => set(value-1)}>
      <MinusIcon size={15}/></button>
    <output aria-label={name}>{value}</output>
    <button aria-label={'Increase ' + name.toLowerCase()} disabled={value >= max} onClick={() => set(value+1)}>
      <PlusIcon size={15}/></button>
  </div>
}

type ApprovalProps = {
  selection?:string
  draft?:ResearchJob
  disabled:boolean
  approve:(job:ResearchJob)=>void
  cancel:()=>void
}

export function ResearchApproval({draft, selection, disabled, approve, cancel}: ApprovalProps) {
  const [topic, setTopic] = useState(draft?.topic ?? '')
  // A prior report can prefill the topic and counts, never browser permissions.
  const [browser,setBrowser] = useState<BrowserMode>()
  const [mode, setMode] = useState<'short'|'deep'>(draft?.mode ?? 'short')
  // Preserve edits to each mode's limits while comparing the two options.
  const [budgets, setBudgets] = useState<Record<'short'|'deep',Budget>>({
    short: draft && !draft.mode ? draft : presets[1],
    deep: draft?.mode === 'deep' ? draft : presets[2],
  })
  const {searches,pages} = budgets[mode]
  function setBudget(searches:number, pages:number) {
    if (pages<2) setBrowser(undefined)
    setBudgets({...budgets, [mode]:{searches,pages}})
  }
  function chooseMode(next:'short'|'deep') {
    if (budgets[next].pages<2) setBrowser(undefined)
    setMode(next)
  }
  const normalized = topic.trim().replace(/\s+/gu,' ')
  const hasLink = /\/\/|\bwww\.|\b(?:https?|ftp|file|mailto|javascript):/i.test(normalized.normalize('NFKC'))
  const invalid = hasLink || normalized.length < 3 || normalized.length > 400
  return <div className={'researchApproval'+(browser?' browserBudget':'')}>
    <div className="segmented researchModes" role="group" aria-label="Report type" aria-describedby="reportHint">
      <button aria-pressed={mode==='short'} onClick={()=>chooseMode('short')}><FileTextIcon size={16}/>Short report</button>
      <button aria-pressed={mode==='deep'} onClick={()=>chooseMode('deep')}><BinocularsIcon size={17}/>Deep Research</button>
    </div>
    <p id="reportHint" aria-live="polite">{browser
      ? mode==='deep' ? 'Sections checked locally. Allow several minutes.' : 'Fold writes a short, cited report locally.'
      : mode==='deep'
      ? 'Fold writes and checks each section on this Mac. Depth depends on the evidence. Allow several minutes.'
      : 'Fold compares sources and writes a concise cited report on this Mac.'}</p>
    {selection && !topic && <button className="outline" type="button" onClick={()=>setTopic(selection)}>
      Use selected text ({selection.length} characters)
    </button>}
    <label htmlFor="topic">Research topic</label>
    <textarea id="topic" rows={3} autoFocus spellCheck={false} autoCorrect="off" autoComplete="off"
      value={topic} aria-describedby="topicHint" onChange={e => setTopic(e.target.value)}
      placeholder="How do MLX and Core ML compare for on-device machine learning?"/>
    <small id="topicHint" className={hasLink || normalized.length > 400 ? 'invalid' : ''}>
      {hasLink ? 'Enter a topic without links. Use Web to read a specific URL.' :
        normalized.length > 400 ? 'Shorten the topic to 400 characters.' :
        'Only this topic guides searches. Omit private details.'}</small>
    <div className="limitHead"><b>Browsing budget</b>
      <div className="segmented" role="group" aria-label="Budget presets">
        {presets.map(p => <button key={p.name} aria-pressed={searches === p.searches && pages === p.pages}
          onClick={() => setBudget(p.searches,p.pages)}>{p.name}</button>)}
      </div>
    </div>
    <div className="researchLimits">
      <Limit name="Searches" min={1} max={4} value={searches} set={value=>setBudget(value,pages)}/>
      <Limit name="Page reads" min={0} max={8} value={pages} set={value=>setBudget(searches,value)}/>
    </div>
    {!browser && <small>Attempts include failures. Each lookup can follow up to four redirects.</small>}
    <BrowserPicker value={{browser}} pages={pages} change={options=>setBrowser(options.browser)}/>
    <div className="researchDisclosure"><GlobeIcon size={18}/><span>
      {browser ? 'Mwmbl sees searches. Sites see your IP. Chat and files stay local.'
        : 'One run sends queries to Mwmbl '+(pages > 0
          ? 'and opens public results automatically.' : 'using search excerpts only.')+' Your chat and files stay on this Mac.'}
    </span></div>
    <div className="confirm">
      {disabled && <small>Wait for Fold to be ready.</small>}
      <button className="outline" onClick={cancel}>Cancel</button>
      <button className="approve" disabled={invalid || disabled}
        onClick={() => approve({topic:normalized, searches, pages, browser, mode:mode==='deep' ? mode : undefined})}>Approve &amp; start</button>
    </div>
  </div>
}

export function incompleteReport(turn:Turn) {
  return !!turn.error || (turn.research?.mode==='deep' && /^### Research limits$/m.test(turn.answer))
}

export function ResearchStatus({turn, active}: {turn:Turn; active:boolean}) {
  const limit = turn.research!
  const used:Budget = turn.usage || {searches:0, pages:0}
  const deep = limit.mode==='deep'
  const name = deep ? 'Deep Research' : 'Research'
  const heading = active ? (deep ? name : 'Researching') :
    /^## Evidence digest$/m.test(turn.answer) ? 'Research notes' :
    incompleteReport(turn) ? name + ' incomplete' : name + ' report'
  return <div className="researchStatus">
    <b><BinocularsIcon size={18}/>{heading}</b>
    <span aria-label="Budget used">{used.searches} / {limit.searches} searches
      {limit.pages > 0 ? ' · ' + used.pages + ' / ' + limit.pages + ' page reads' : ' · Snippets only'}
      {limit.browser && ' · '+browserLabel(limit.browser)+' allowed'}</span>
  </div>
}

// Count distinct citations. Opened pages can include failed reads, and not
// every result in the bibliography necessarily supports a claim in the report.
export function reportCitations(turn:Turn) {
  const cited = new Set<number>()
  for (const match of turn.answer.matchAll(/\[(\d+(?:,\s*\d+)*)\]/g)) {
    for (const id of match[1].split(',').map(Number)) if (turn.sources?.[id-1]) cited.add(id)
  }
  const pages = [...cited].filter(id => turn.sources![id-1].read).length
  const snippets = cited.size - pages
  const counts = [
    pages && pages + (pages === 1 ? ' page' : ' pages'),
    snippets && snippets + (snippets === 1 ? ' search excerpt' : ' search excerpts'),
  ].filter(Boolean).join(' and ')
  return {cited, counts}
}

export const ResearchGuide = memo(function ResearchGuide({turn}:{turn:Turn}) {
  if (!turn.answer) return null
  const deep = turn.research?.mode==='deep'
  const {counts} = reportCitations(turn)
  const headings = [...turn.answer.matchAll(/^#{2,3}[ \t]+(.+)$/gm)].map(match=>match[1])
  if (!counts && headings.length < 2) return null
  function jump(index?:number) {
    const section = document.getElementById(turn.id)
    if (!section) return
    let target:HTMLElement | null | undefined
    if (index === undefined) {
      const sources = section.querySelector<HTMLDetailsElement>('details.sources')
      if (!sources) return
      sources.open = true
      target = sources.querySelector('summary')
    } else if (index === -1) {
      target = section.querySelector<HTMLElement>('.researchStatus')
    } else {
      target = section.querySelectorAll<HTMLElement>('.markdown :is(h2,h3)')[index]
    }
    if (target && index !== undefined) target.tabIndex = -1
    target?.focus({preventScroll:true})
    target?.scrollIntoView({block:'start'})
  }
  return <div className={deep ? 'researchGuide deepGuide' : 'researchGuide'}>
    {counts && <button title="Show sources" onClick={()=>jump()}><BookOpenIcon size={15}/>Cites {counts}</button>}
    {headings.length >= 2 && <select aria-label="Jump to report section" value=""
      onChange={e=>jump(Number(e.target.value))}>
      <option disabled value="">Jump to…</option>
      {deep && <option value="-1">Report start</option>}
      {headings.map((label,i)=><option key={i} value={i}>{label}</option>)}
    </select>}
  </div>
})

export type Citation = {source:Source; id:number; claim?:string}

// Preview the exact text used in this run without another page request.
export function CitationPreview({citation, close}:{citation:Citation; close:()=>void}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const {source, id, claim} = citation
  const label = 'Source ' + id
  useEffect(()=>{
    dialog.current!.showModal()
  },[])
  return createPortal(<dialog className="citationPreview" ref={dialog} aria-label={label} onClose={close}
    onKeyDown={event=>event.stopPropagation()}
    onClick={event=>{if (event.target===dialog.current) dialog.current.close()}}>
    <div className="dialogBody">
      <div className="dialogHead">
        <h2>{label} · {source.browser ? browserLabel(source.browser) : source.read ? 'Page excerpt' : 'Search excerpt'}</h2>
        <button className="icon" aria-label="Close preview" onClick={()=>dialog.current?.close()}><XIcon/></button>
      </div>
      <b>{source.title}</b>
      <a href={source.url} target="_blank" rel="noopener noreferrer nofollow" title={source.url}>
        {new URL(source.url).hostname}<ArrowUpRightIcon size={14}/>
      </a>
      {claim && <p className="citedClaim" tabIndex={0}>{claim}</p>}
      {!source.read && <small>Fold only saw a search excerpt. Check the original page for context.</small>}
      <p className="citedPassage" aria-label="Selected text" tabIndex={0}>{source.writerExcerpt || source.excerpt}</p>
      {source.writerExcerpt && <details className="passages">
        <summary>Show more context</summary>
        <p>{source.excerpt}</p>
      </details>}
    </div>
  </dialog>,document.body)
}
