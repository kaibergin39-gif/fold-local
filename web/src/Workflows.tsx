import { logged } from './activityLog'
import { useEffect, useRef, useState } from 'react'
import { ArrowLeftIcon, ArrowUpRightIcon, CheckCircleIcon, CircleNotchIcon, DownloadSimpleIcon,
  FileTextIcon, FlaskIcon, NotePencilIcon, PaperclipIcon, PlayIcon, StopIcon, UsersThreeIcon,
  WarningCircleIcon } from '@phosphor-icons/react'
import type { ActionItem } from './ActionItems'
import { readDocument, type Progress } from './client'
import './workflows.css'

const plans = {
  meeting: {
    name: 'Meeting', icon: UsersThreeIcon, label: 'Meeting notes',
    intro: 'Extract commitments, check names and deadlines, then draft a follow-up email.',
    sample: 'Lena will share the agenda on Tuesday. Jacob will book the room by Friday. We have yet to choose a caterer.',
  },
  brief: {
    name: 'Brief', icon: FileTextIcon, label: 'Source material',
    intro: 'Select key passages and turn them into an executive brief with supporting excerpts.',
    sample: 'The pilot reduced waste by 18%. We tested one site for six weeks, so the results may differ at larger sites. The team will review costs next month.',
  },
  edit: {
    name: 'Edit', icon: NotePencilIcon, label: 'Draft to edit',
    intro: 'Identify facts to preserve, revise for clarity and check the figures and contact details.',
    sample: 'Hi Noor, I just wanted to write to let you know that we have now confirmed that the Atlas budget is $350. Could you please go ahead and update the tracker?',
  },
  evaluate: {
    name: 'Tests', icon: FlaskIcon, label: 'Quality tests',
    intro: 'Run all three workflows against fixed examples on the installed model. Fold checks each draft for expected details and shows any misses.',
    sample: '',
  },
}

type Kind = keyof typeof plans
type Evaluation = {checks:Record<string,boolean>; excerpts:number; omitted:number; revised:boolean}
type Case = {name:string; passed:boolean; detail:string; source:string; draft:string}
type Score = {passed:number; total:number}
type Result = {text:string; draft:string; actions?:ActionItem[]; revision:string}
type Event = Partial<Result> & {
  progress?:Progress; evaluation?:Evaluation; case?:Case; score?:Score; done?:boolean; error?:string
}
type Props = {onReview:(items:ActionItem[],source:string,revision:string)=>void; initial:string; insert:(text:string)=>void; close:()=>void}

export async function stream(path:string, body:object, signal:AbortSignal, receive:(event:Event)=>void, log=true) {
  const {kind}=body as {kind?:string}
  const action=kind==='meeting'||kind==='edit'||kind==='brief'?kind:'evaluate'
  return logged(log?{action}:undefined,()=>receiveStream(path,body,signal,receive),signal)
}

async function receiveStream(path:string,body:object,signal:AbortSignal,receive:(event:Event)=>void) {
  const response = await fetch('/api/workflows/' + path, {
    method:'POST', headers:{'content-type':'application/json','x-fold':'1'},
    body:JSON.stringify(body), signal,
  })
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    throw new Error(data?.detail || 'Check the local model and try again.')
  }
  if (!response.body) throw new Error('No response from Fold.')
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let pending = ''
  try {
    while (true) {
      const part = await reader.read()
      if (part.done) throw new Error('The local connection closed. Please retry.')
      pending += part.value
      const lines = pending.split('\n')
      pending = lines.pop()!
      for (const line of lines) {
        const event:Event = JSON.parse(line)
        if (event.error) throw new Error(event.error)
        if (event.done) return
        receive(event)
      }
    }
  } finally {
    await reader.cancel().catch(() => {})
  }
}

function download(name:string, text:string) {
  const url = URL.createObjectURL(new Blob([text], {type:'text/plain;charset=utf-8'}))
  const link = document.createElement('a')
  link.download = 'Fold ' + name + '.txt'
  link.href = url
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function report(score:Score, cases:Case[]) {
  const header = 'Fold · Workflow tests\n' + score.passed + ' of ' + score.total + ' tests passed'
  const sections = cases.map(test => [
    test.name + ' · ' + (test.passed ? 'Passed' : 'Review'), test.detail,
    'Test input', test.source, 'Generated draft', test.draft || 'No draft passed the checks.',
  ].join('\n'))
  download('workflow tests', [header, ...sections].join('\n\n'))
}

function Checks({review}: {review:Evaluation}) {
  const checks = Object.entries(review.checks)
  return <>
    <details className="wfChecks">
      <summary>{checks.filter(([,ok]) => ok).length} of {checks.length} checks passed
        {review.revised ? ' after revision' : ''}</summary>
      {checks.map(([name, passed]) => <div key={name} className={passed ? '' : 'wfError'}>
        {passed ? <CheckCircleIcon/> : <WarningCircleIcon/>}<span>{name}</span>
        <span className="wfStatus">{passed ? 'Passed' : 'Review'}</span>
      </div>)}
      <small>Matched {review.excerpts} {review.excerpts === 1 ? 'excerpt' : 'excerpts'}.
        Review the meaning and attributions before sharing.</small>
    </details>
    {review.omitted > 0 && <small role="alert">Fold omitted unverified excerpts or fields. Check your source.</small>}
  </>
}

function CaseResults({items}: {items:Case[]}) {
  return items.map(test => <details className="wfCase" key={test.name}>
    <summary><b>{test.name} · {test.passed ? 'Passed' : 'Review'}</b> {test.detail}</summary>
    <small>Test input</small><div>{test.source}</div>
    <small>Generated draft</small><div>{test.draft || 'No draft passed the checks.'}</div>
  </details>)
}

function Running({log, stop}: {log:Progress[]; stop:()=>void}) {
  const [seconds, setSeconds] = useState(0)
  useEffect(() => {
    const start = Date.now()
    const timer = setInterval(() => setSeconds(Math.floor((Date.now() - start) / 1000)), 1000)
    return () => clearInterval(timer)
  }, [])
  const last = log.at(-1)
  return <div className="wfRun">
    <div role="status">
      <CircleNotchIcon className="spin" size={20}/>
      <div><b>{last?.label || 'Starting locally'}</b>
        <small>{last?.step && last.total ? last.step + ' of ' + last.total + ' · ' : ''}{last?.detail}</small>
      </div>
    </div>
    <span>{seconds}s</span>
    <button className="outline" onClick={stop}><StopIcon size={15}/>Stop</button>
  </div>
}

export function WorkflowsPanel({initial, insert, close, onReview}: Props) {
  const [copy,setCopy]=useState('')
  const [kind, setKind] = useState<Kind>('meeting')
  const [text, setText] = useState(initial)
  const [reading, setReading] = useState(false)
  const [active, setActive] = useState(false)
  const [error, setError] = useState('')
  const [log, setLog] = useState<Progress[]>([])
  const [review, setReview] = useState<Evaluation>()
  const [result, setResult] = useState<Result>()
  const [score, setScore] = useState<Score>()
  const [cases, setCases] = useState<Case[]>([])
  const controller = useRef<AbortController | null>(null)
  const file = useRef<HTMLInputElement>(null)
  const plan = plans[kind]
  const tests = kind === 'evaluate'
  const invalid = !tests && (!text.trim() || text.length > 24000)
  useEffect(() => () => controller.current?.abort(), [])

  function reset() {
    setError(''); setReview(undefined); setResult(undefined); setScore(undefined); setCases([]); setLog([])
  }
  async function attach(source?:File) {
    if (!source) return
    reset()
    setReading(true)
    try {
      const doc = await readDocument(source)
      setText(previous => previous.trim() ? previous + '\n\n' + doc.text : doc.text)
    } catch (problem) {
      setError((problem as Error).message)
    } finally { setReading(false) }
  }
  async function run() {
    if (invalid || reading || controller.current) return
    const handle = new AbortController()
    controller.current = handle
    reset()
    setCopy('')
    setActive(true)
    try {
      const data = tests ? {} : {kind, text:text.trim()}
      let finished = false
      await stream(tests ? 'evaluate' : 'run', data, handle.signal, part => {
        if (part.progress) setLog(previous => [...previous, part.progress!])
        if (part.evaluation) setReview(part.evaluation)
        if (part.case) setCases(previous => [...previous, part.case!])
        if (part.score) {setScore(part.score); finished = true}
        if (part.text && part.draft) {
          setResult({text:part.text, draft:part.draft,actions:part.actions,revision:crypto.randomUUID()})
          finished = true
        }
      })
      if (!finished) setError('No result came back. Please try again.')
    } catch (problem) {
      setResult(undefined)
      setScore(undefined)
      setError(handle.signal.aborted ? 'Stopped. Your input is unchanged.' : (problem as Error).message)
    } finally {
      controller.current = null
      setActive(false)
    }
  }

  return <div className="wfPanel">
    {result && !active ? <>
      <div className="wfTitle"><b>{plan.name} result</b>
        <button className="outline" onClick={() => download(plan.name,result.text)}>
          <DownloadSimpleIcon/>Download
        </button>
      </div>
      {review && <Checks review={review}/>}
      <div className="wfResult" tabIndex={0} role="region" aria-label="Workflow result">{result.text}</div>
      {copy && <small role="status">{copy}</small>}
      <div className="confirm draftActions">
        <button className="outline" onClick={reset}><ArrowLeftIcon/>Back</button>
        {!!result.actions?.length && <button className="outline" onClick={()=>onReview(result.actions!,'Meeting notes',result.revision)}>Review tasks</button>}
        <button className="outline" onClick={async()=>{
          try {await navigator.clipboard.writeText(result.draft.trim());setCopy('Copied the draft only.')}
          catch {setCopy('Clipboard unavailable. Select the draft to copy it.')}
        }}>{kind==='meeting'?'Copy email':'Copy draft'}</button>
        <button className="wfPrimary" title="Open in new draft" onClick={() => {insert(result.draft.trim()); close()}}>
          Use draft in chat<ArrowUpRightIcon/>
        </button>
      </div>
    </> : <>
      <div className="segmented" role="group" aria-label="Workflow">
        {(Object.keys(plans) as Kind[]).map(key => {
          const Icon = plans[key].icon
          return <button key={key} aria-pressed={kind === key} disabled={reading || active}
            onClick={() => {setKind(key); reset()}}><Icon size={16}/>{plans[key].name}</button>
        })}
      </div>
      <p>{plan.intro}</p>
      {!tests && !active && <>
        <div className="wfTitle"><label htmlFor="wfSource">{plan.label}</label>
          {!text && <button className="wfSample" disabled={reading} onClick={() => setText(plan.sample)}>Try example</button>}
        </div>
        <textarea id="wfSource" autoCorrect="off" autoComplete="off" spellCheck={false} rows={5}
          value={text} disabled={reading} aria-describedby="wfLength" placeholder="Paste text or add a document…"
          onChange={event => {setText(event.target.value); reset()}}/>
        <div className="wfTitle">
          <input ref={file} type="file" hidden accept=".txt,.md,.csv,.pdf,.docx" onChange={event => {
            void attach(event.target.files?.[0])
            event.target.value = ''
          }}/>
          <button className="wfAdd" onClick={() => file.current?.click()} disabled={reading}>
            <PaperclipIcon size={16}/>{reading ? 'Reading…' : 'Add document'}
          </button>
          <small id="wfLength" className={text.length > 24000 ? 'wfError' : ''}>{text.length.toLocaleString()} / 24,000</small>
        </div>
      </>}
      {active && <Running log={log} stop={() => controller.current?.abort()}/>}
      {score && <div className="wfTitle">
        <b role="status">{score.passed} of {score.total} tests passed</b>
        <button className="wfAdd" onClick={() => report(score,cases)}><DownloadSimpleIcon/>Save results</button>
      </div>}
      {tests && <CaseResults items={cases}/>}
      {!active && review && <Checks review={review}/>}
      {error && <p className="wfError" role="alert">{error}</p>}
      <small className="wfNote">{active
        ? 'Running on this Mac. Closing this window stops the run.'
        : tests ? 'Tests use a separate example for each workflow and can take several minutes. Your draft stays out of the tests.'
        : 'Processed on this Mac. No browsing or sending. Download the result before closing.'}</small>
      {!active && <div className="confirm">
        <button className="outline" onClick={close}>Close</button>
        <button className="wfPrimary" onClick={() => void run()} disabled={reading || invalid}>
          <PlayIcon weight="fill" size={14}/>{tests ? 'Run tests' : 'Run workflow'}
        </button>
      </div>}
    </>}
  </div>
}
