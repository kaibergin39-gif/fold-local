import { useState } from 'react'
import { BinocularsIcon, BookOpenIcon, GlobeIcon, MagnifyingGlassIcon, MinusIcon, PlusIcon } from '@phosphor-icons/react'
import type { Budget, ResearchJob, Turn } from './client'
import './research.css'

const presets = [
  {name:'Quick', searches:1, pages:2},
  {name:'Standard', searches:2, pages:4},
  {name:'Deep', searches:4, pages:8},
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
  const [searches, setSearches] = useState(draft?.searches ?? 2)
  const [pages, setPages] = useState(draft?.pages ?? 4)
  const normalized = topic.trim().replace(/\s+/gu,' ')
  const hasLink = /\/\/|\bwww\.|\b(?:https?|ftp|file|mailto|javascript):/i.test(normalized.normalize('NFKC'))
  const invalid = hasLink || normalized.length < 3 || normalized.length > 400
  return <div className="researchApproval">
    <p>Fold will plan searches, compare sources and write a cited report on this Mac.</p>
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
        'Only this topic will guide public searches. Leave out private details.'}</small>
    <div className="limitHead"><b>Browsing budget</b>
      <div className="segmented" role="group" aria-label="Budget presets">
        {presets.map(p => <button key={p.name} aria-pressed={searches === p.searches && pages === p.pages}
          onClick={() => {setSearches(p.searches); setPages(p.pages)}}>{p.name}</button>)}
      </div>
    </div>
    <div className="researchLimits">
      <Limit name="Searches" min={1} max={4} value={searches} set={setSearches}/>
      <Limit name="Page reads" min={0} max={8} value={pages} set={setPages}/>
    </div>
    <small>These are maximum attempts. Failures count. Each lookup can follow up to four redirects.</small>
    <div className="researchDisclosure"><GlobeIcon size={18}/><span>
      Approve one run to send topic-based queries to Mwmbl {pages > 0
        ? 'and visit public results automatically.' : 'using search excerpts only.'} Your chat and files stay private.
    </span></div>
    <div className="confirm">
      {disabled && <small>Wait for Fold to be ready.</small>}
      <button className="outline" onClick={cancel}>Cancel</button>
      <button className="approve" disabled={invalid || disabled}
        onClick={() => approve({topic:normalized, searches, pages})}>Approve &amp; start</button>
    </div>
  </div>
}

export function ResearchStatus({turn, active}: {turn:Turn; active:boolean}) {
  const limit = turn.research!
  const used:Budget = turn.usage || {searches:0, pages:0}
  const heading = turn.error ? 'Research incomplete' : active ? 'Researching' :
    turn.answer.startsWith('## Evidence digest') ? 'Research notes' : 'Research report'
  return <div className="researchStatus">
    <b><BinocularsIcon size={18}/>{heading}</b>
    <span aria-label="Budget used">{used.searches} / {limit.searches} searches
      {limit.pages > 0 ? ' · ' + used.pages + ' / ' + limit.pages + ' page reads' : ' · Snippets only'}</span>
  </div>
}
