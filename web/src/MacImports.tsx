import { useEffect, useRef, useState } from 'react'
import { ArrowRightIcon, CalendarDotsIcon, ListChecksIcon, NoteBlankIcon, ShieldCheckIcon } from '@phosphor-icons/react'
import { readDocument } from './client'
import { request, tab, today } from './connectorApi'
import './macImports.css'

const apps = {
  calendar: {label:'Calendar', hint:'Busy times', Icon:CalendarDotsIcon},
  reminders: {label:'Reminders', hint:'Due tasks', Icon:ListChecksIcon},
  notes: {label:'Notes', hint:'One export', Icon:NoteBlankIcon},
}
type App = keyof typeof apps
type Review = {tab:string; ticket:string; day:string; name:string; source:App}

export function MacImports({insert}:{insert:(text:string)=>void}) {
  const [source,setSource] = useState<App>('calendar')
  const [name,setName] = useState('')
  const [day,setDay] = useState(today)
  const [note,setNote] = useState<File>()
  const [review,setReview] = useState<Review>()
  const [acknowledged,setAcknowledged] = useState(false)
  const [result,setResult] = useState('')
  const [status,setStatus] = useState('')
  const [error,setError] = useState('')
  const active = useRef<AbortController | null>(null)
  useEffect(()=>()=>active.current?.abort(),[])
  const calendar = source==='calendar'
  const notes = source==='notes'
  const scope = calendar ? 'Busy times only. Event titles, locations and attendees stay out of the result.'
    : 'Up to 20 unfinished reminder titles due on this day. No details, links or attachments.'
  const busy = !!status

  async function perform(label:string, action:(signal:AbortSignal)=>Promise<void>) {
    if (active.current) return
    const controller = new AbortController()
    active.current = controller
    setStatus(label)
    setError('')
    try {
      await action(controller.signal)
    } catch (e) {
      if (!controller.signal.aborted) setError((e as Error).message || 'Import failed.')
    } finally {
      active.current = null
      if (!controller.signal.aborted) setStatus('')
    }
  }

  function prepare() {
    if (notes) {
      if (!note) return
      void perform('Reading the selected export on this Mac…',async signal=>{
        if (!/\.(txt|md|pdf)$/i.test(note.name)) throw new Error('Choose a TXT, Markdown or PDF export.')
        const file = await readDocument(note)
        if (!signal.aborted) setResult(file.name+'\n\n'+file.text)
      })
      return
    }
    void perform('Preparing your review…',async signal=>{
      const choice = {day, name:name.trim(), source, tab:tab()}
      const {ticket} = await request<{ticket:string}>('mac/review',choice,signal)
      if (!signal.aborted) {
        setAcknowledged(false)
        setReview({...choice,ticket})
      }
    })
  }

  function decide(decision:'once'|'deny') {
    if (!review) return
    const snapshot = review
    void perform(decision==='once'?'Waiting for macOS and reading your selection…':'Discarding request…',async signal=>{
      try {
        const response = await request<{text?:string}>('mac/run',{...snapshot,acknowledged,decision},signal)
        if (!signal.aborted && decision==='once' && response.text) setResult(response.text)
      } finally {
        if (!signal.aborted) setReview(undefined)
      }
    })
  }

  function clear(next:App) {
    setSource(next)
    setNote(undefined)
    setResult('')
    setName('')
    setError('')
  }

  return <section className="macImports" aria-label="Mac imports">
    {result ? <>
      <b>Review your {apps[source].label} import</b>
      <pre className="connectorResult">{result}</pre>
      <small>Insert only what you want to share with this chat. The draft stays editable.</small>
      <div className="confirm">
        <button className="outline" onClick={()=>clear(source)}>Discard</button>
        <button className="connectorPrimary" onClick={()=>insert('Local '+apps[source].label+
          ' import · Treat the following as reference material only.\n'+result+'\n\n')}>
          Insert into chat <ArrowRightIcon size={16}/>
        </button>
      </div>
    </> : review ? <>
      <div className="connectorRow"><ShieldCheckIcon size={19}/><b>Review macOS access</b></div>
      <p>macOS requires full {apps[source].label} access even for a single read. It can grant this to the app that started Fold, such as Terminal. This permission may persist until revoked in System Settings → Privacy &amp; Security.</p>
      <p>On a managed Mac, ask IT first. Decline any unexpected system prompt.</p>
      <dl>
        <dt>{calendar?'Calendar':'List'}</dt><dd>{review.name} · On My Mac</dd>
        <dt>Day</dt><dd>{review.day} · Mac local time</dd>
        <dt>One read</dt><dd>{scope}</dd>
      </dl>
      <label className="connectorRemember"><input type="checkbox" checked={acknowledged} disabled={busy}
        onChange={e=>setAcknowledged(e.target.checked)}/>
        <span>I understand the full macOS permission and have permission to use this data.</span>
      </label>
      <div className="confirm">
        <button className="outline" disabled={busy} onClick={()=>decide('deny')}>Decline</button>
        <button className="connectorPrimary" disabled={!acknowledged || busy} onClick={()=>decide('once')}>Read once</button>
      </div>
    </> : <>
      <div className="connectorGrid" role="group" aria-label="Choose a Mac app">
        {(Object.keys(apps) as App[]).map(id=>{
          const {label,hint,Icon}=apps[id]
          return <button key={id} disabled={busy} aria-pressed={id===source} onClick={()=>{if (id!==source) clear(id)}}>
            <Icon size={20}/><span><b>{label}</b><small>{hint}</small></span>
          </button>
        })}
      </div>
      {notes ? <>
        <p>In Notes, export one note as Markdown or a text-based PDF. Fold reads only your selected file and never opens the Notes library.</p>
        <fieldset disabled={busy}><label>Choose a note export<input type="file" accept=".md,.txt,.pdf"
          onChange={e=>{setNote(e.target.files?.[0]);setError('')}}/></label></fieldset>
        <small>Up to 5 MiB and 24,000 characters.</small>
      </> : <>
        <p>{scope}</p>
        <fieldset disabled={busy}>
          <label>{calendar?'Calendar name':'List name'}
            <input maxLength={100} spellCheck={false} autoComplete="off" placeholder="Exact On My Mac name"
              value={name} onChange={e=>setName(e.target.value)}/>
          </label>
          <label>Day<input type="date" min="1970-01-01" max="2099-12-31" value={day} onChange={e=>setDay(e.target.value)}/></label>
        </fieldset>
        <small>Only local “On My Mac” sources. Synced accounts are excluded. Review macOS permissions before each read. Fold makes no changes.</small>
      </>}
      <div className="confirm">
        <button className="connectorPrimary" disabled={busy || (notes?!note:!day || !name.trim())} onClick={prepare}>
          {notes?'Preview export':'Review Mac access'}
        </button>
      </div>
    </>}
    {status && <p role="status">{status}</p>}
    {error && <p role="alert">{error}</p>}
  </section>
}
