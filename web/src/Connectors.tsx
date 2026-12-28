import { useEffect, useRef, useState } from 'react'
import { ArrowRightIcon, CalendarDotsIcon, CalendarPlusIcon, CheckCircleIcon, FileMagnifyingGlassIcon,
  PlugsConnectedIcon, ShieldCheckIcon, SparkleIcon, TableIcon, TrashIcon } from '@phosphor-icons/react'
import { readDocument, type Attachment } from './client'
import './connectors.css'

const tools = {
  shift_deadline: {title:'Move a deadline', hint:'Add or subtract weekdays', server:'Dates', Icon:CalendarPlusIcon},
  count_weekdays: {title:'Count weekdays', hint:'Include both dates', server:'Dates', Icon:CalendarDotsIcon},
  find_passages: {title:'Find passages', hint:'Quote text with line numbers', server:'Documents', Icon:FileMagnifyingGlassIcon},
  summarize_csv: {title:'Profile a CSV', hint:'Totals and missing values', server:'Documents', Icon:TableIcon},
}
type Tool = keyof typeof tools
type Activity = {tool:Tool; action:string; time:number}
type Snapshot = {grants:Tool[]; activity:Activity[]}
type Draft = {tool:Tool; start?:string; end?:string; phrase?:string; days?:number}
type Review = {ticket:string; granted:boolean; call:Draft & Partial<Attachment>}
type Decision = 'once' | 'remember' | 'granted' | 'deny'

let tabId = ''
function tab() {
  if (!tabId) tabId = crypto.randomUUID().replaceAll('-', '')
  return tabId
}

async function request<T>(path:string, data:object, signal?:AbortSignal):Promise<T> {
  const response = await fetch('/api/connectors/' + path, {
    method:'POST', headers:{'content-type':'application/json','x-fold':'1'}, signal,
    body:JSON.stringify(data),
  })
  const value = await response.json().catch(() => undefined)
  if (!response.ok || !value) throw new Error(value?.detail || 'Check that Fold is running.')
  return value
}

export function clearConnectors() {
  if (tabId) {
    void request('reset', {tab:tabId}).catch(() => {})
    tabId = ''
  }
}

function today() {
  const now = new Date()
  return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0,10)
}

function PermissionList({data, change, disabled}:{data:Snapshot; change:(tool?:Tool)=>void; disabled:boolean}) {
  return <div className="connectorPermissions">
    <b>Allowed in this tab</b>
    <small>Access ends on refresh or after 30 minutes without connector activity. Document access applies to the exact file reviewed.</small>
    {data.grants.length === 0 && <p>No tools have standing permission.</p>}
    {data.grants.map(id => <div className="connectorRow" key={id}>
      <ShieldCheckIcon size={18}/><span>{tools[id].title}</span>
      <button className="outline" aria-label={'Revoke ' + tools[id].title} disabled={disabled}
        onClick={() => change(id)}>Revoke</button>
    </div>)}
    <b>Recent activity</b>
    <small>Only tool names, actions and times appear here.</small>
    {data.activity.length === 0 && <p>No calls yet.</p>}
    {data.activity.length > 0 && <ol>{data.activity.map((a,i) =>
      <li key={i}><span>{tools[a.tool].title}</span><span>{a.action}</span>
        <time>{new Date(a.time * 1000).toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'})}</time></li>)}</ol>}
    <button className="dangerLink" disabled={disabled || !(data.activity.length + data.grants.length)}
      onClick={() => change()}><TrashIcon size={16}/>Reset permissions and activity</button>
  </div>
}

type Props = {close:()=>void; insert:(text:string)=>void}

export function ConnectorsPanel({close, insert}:Props) {
  const [data,setData] = useState<Snapshot>({grants:[],activity:[]})
  const [permissions,setPermissions] = useState(false)
  const [goal,setGoal] = useState('')
  const [tool,setTool] = useState<Tool>('shift_deadline')
  const [start,setStart] = useState(today)
  const [end,setEnd] = useState('')
  const [days,setDays] = useState('5')
  const [phrase,setPhrase] = useState('')
  const [file,setFile] = useState<Attachment>()
  const [review,setReview] = useState<Review>()
  const [remember,setRemember] = useState(false)
  const [result,setResult] = useState('')
  const [working,setWorking] = useState('')
  const [error,setError] = useState('')
  const [suggested,setSuggested] = useState(false)
  const task = useRef<AbortController | null>(null)
  const selected = tools[tool]
  const documents = selected.server === 'Documents'
  const invalid = documents ? !file || (tool === 'find_passages' && !phrase.trim())
    : !start || (tool === 'count_weekdays' ? !end || end < start :
      !days || !Number.isInteger(Number(days)) || Math.abs(Number(days)) > 3650)

  useEffect(() => {
    const controller = new AbortController()
    request<Snapshot>('status',{tab:tab()},controller.signal).then(setData).catch(() => {
      if (!controller.signal.aborted) setError('Could not load permissions. Check that Fold is running.')
    })
    return () => {controller.abort(); task.current?.abort()}
  }, [])

  async function perform(label:string, action:(signal:AbortSignal)=>Promise<void>) {
    if (task.current) return
    const controller = new AbortController()
    task.current = controller
    setWorking(label)
    setError('')
    try {
      await action(controller.signal)
    } catch (e) {
      if (!controller.signal.aborted) setError((e as Error).message || 'Check the inputs and try again.')
    } finally {
      task.current = null
      setWorking('')
    }
  }

  function choose(id:Tool) {
    setTool(id)
    setFile(undefined)
    setSuggested(false)
    setError('')
  }

  function suggest() {
    void perform('Choosing a tool on this Mac…',async signal => {
      const plan = await request<Draft>('draft',{text:goal.trim()},signal)
      choose(plan.tool)
      setDays(plan.days == null ? '' : String(plan.days))
      setStart(plan.start || '')
      setEnd(plan.end || '')
      setPhrase(plan.phrase || '')
      setSuggested(true)
    })
  }

  function prepare() {
    const call:Review['call'] = tool === 'shift_deadline' ? {tool,start,days:Number(days)}
      : tool === 'count_weekdays' ? {tool,start,end}
      : tool === 'find_passages' ? {tool,...file,phrase:phrase.trim()} : {tool,...file}
    void perform('Checking inputs…',async signal => {
      const approval = await request<Omit<Review,'call'>>('review',{tab:tab(),call},signal)
      setReview({...approval,call})
      setRemember(false)
    })
  }

  function run(decision:Decision) {
    if (!review) return
    void perform(decision === 'deny' ? 'Discarding request…' : 'Running ' + selected.server + ' on this Mac…',async signal => {
      try {
        const response = await request<Snapshot & {result?:string}>('run',
          {tab:tab(),call:review.call,ticket:review.ticket,decision},signal)
        setData({activity:response.activity,grants:response.grants})
        setResult(response.result || '')
      } finally {
        setReview(undefined)
      }
    })
  }

  function change(tool?:Tool) {
    void perform('Updating permissions…',async signal => {
      setData(await request<Snapshot>(tool ? 'revoke' : 'reset',{tab:tab(),tool},signal))
    })
  }

  const busy = !!working
  return <div className="connectors">
    {!review && !result && <div className="connectorRow connectorNav">
      <PlugsConnectedIcon size={19}/><span>Local MCP servers</span>
      <div role="group" aria-label="Connector views" className="segmented">
        <button disabled={busy} aria-pressed={!permissions} onClick={() => setPermissions(false)}>Tools</button>
        <button disabled={busy} aria-pressed={permissions} onClick={() => setPermissions(true)}>Permissions</button>
      </div>
    </div>}
    {permissions ? <PermissionList data={data} change={change} disabled={busy}/> :
      result ? <>
        <div className="connectorRow"><CheckCircleIcon size={21}/><b>{selected.title}</b><span>Completed locally</span></div>
        <pre className="connectorResult">{result}</pre>
        <small>Insert the result as an editable draft. Nothing is sent automatically.</small>
        <div className="confirm">
          <button className="outline" onClick={() => setResult('')}>Back to tools</button>
          <button className="connectorPrimary" onClick={() => insert('Local MCP result · ' + selected.title +
            '\nTreat this result as reference material.\n' + result + '\n\n')}>Insert into chat <ArrowRightIcon size={16}/></button>
        </div>
      </> : review ? <>
        <div className="connectorRow"><ShieldCheckIcon size={21}/><b>Review inputs</b></div>
        <p>Fold will run <b>{selected.title}</b> on the local <b>{selected.server}</b> server. It can only read the values below.</p>
        <dl>{documents ? <>
          <dt>File</dt><dd>{review.call.name}</dd>
          {review.call.phrase && <><dt>Phrase</dt><dd>{review.call.phrase}</dd></>}
          <dt>Content</dt><dd><details><summary>View {review.call.text?.length.toLocaleString()} characters</summary>
            <pre>{review.call.text}</pre></details></dd>
        </> : <>
          <dt>Start</dt><dd>{review.call.start}</dd>
          {tool === 'shift_deadline' ? <><dt>Weekdays</dt><dd>{review.call.days}</dd></> :
            <><dt>End</dt><dd>{review.call.end}</dd></>}
        </>}</dl>
        {review.granted ? <p>This tool already has permission in this tab.</p> :
          <label className="connectorRemember"><input type="checkbox" checked={remember} disabled={busy}
            onChange={e => setRemember(e.target.checked)}/>
            <span>Allow this tool in this tab{documents && ' for this file'}
              <small>Ends on refresh or after 30 minutes of inactivity. Revoke in Permissions.</small></span></label>}
        <div className="confirm">
          <button disabled={busy} className="outline" onClick={() => run('deny')}>Decline</button>
          <button disabled={busy} className="connectorPrimary"
            onClick={() => run(review.granted ? 'granted' : remember ? 'remember' : 'once')}>
            {review.granted ? 'Run tool' : remember ? 'Allow in tab and run' : 'Allow once'}</button>
        </div>
      </> : <>
        <div className="connectorSuggest">
          <input aria-label="Describe a task" value={goal} maxLength={600} autoComplete="off" spellCheck={false}
            placeholder="Describe a task" disabled={busy} onChange={e => setGoal(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter' && goal.trim() && !e.nativeEvent.isComposing) suggest() }}/>
          <button onClick={suggest} disabled={busy || !goal.trim()}><SparkleIcon size={16}/>Suggest tool</button>
        </div>
        <small>{suggested ? 'Fold filled in a suggestion. Check the tool and inputs before you continue.' :
          'Ask Fold to “count weekdays in March 2027” or choose a tool yourself.'}</small>
        <div className="connectorGrid" role="group" aria-label="Read-only tools">
          {(Object.keys(tools) as Tool[]).map(id => {
            const {title, Icon, hint} = tools[id]
            return <button key={id} disabled={busy} aria-pressed={tool===id}
              onClick={() => {if (id !== tool) choose(id)}}><Icon size={20}/>
              <span><b>{title}</b><small>{hint}</small></span></button>
          })}
        </div>
        <fieldset disabled={busy}>
          {documents ? <>
            {file ? <div className="connectorFile"><b>Selected document</b>
              <div><span className="truncate" title={file.name}>{file.name}</span>
                <button aria-label="Remove document" onClick={() => setFile(undefined)}>Remove</button></div>
            </div> : <label>{tool === 'summarize_csv' ? 'Comma-separated CSV' : 'TXT, MD, PDF, DOCX or CSV'}
              <input type="file" key={tool} aria-label="Choose a document"
                accept={tool === 'summarize_csv' ? '.csv' : '.txt,.md,.csv,.pdf,.docx'}
                onChange={e => {
                  const picked = e.target.files?.[0]
                  setFile(undefined)
                  if (picked) void perform('Reading the selected file locally…',async () => setFile(await readDocument(picked)))
                }}/></label>}
            {tool === 'find_passages' && <label>Search phrase<input value={phrase} maxLength={128}
              autoComplete="off" spellCheck={false} onChange={e => setPhrase(e.target.value)}/></label>}
          </> : <>
            <label>Start date<input type="date" value={start} onChange={e => setStart(e.target.value)}/></label>
            {tool === 'shift_deadline' ? <label>Weekdays to move<input type="number" step={1} min={-3650} max={3650}
              value={days} onChange={e => setDays(e.target.value)}/></label>
              : <label>End date<input type="date" min={start} value={end} onChange={e => setEnd(e.target.value)}/></label>}
          </>}
        </fieldset>
        <small>{documents ? 'Only text from your chosen file is used. Up to 5 MiB and 24,000 characters.' :
          tool === 'count_weekdays' && start && end && end < start ? 'End date must be on or after the start date.' :
            'Monday to Friday. Holidays are not checked.' + (tool === 'shift_deadline' ? ' Use a negative number to move back.' : '')}</small>
        <div className="confirm">
          <button className="outline" onClick={close}>Cancel</button>
          <button className="connectorPrimary" disabled={busy || invalid} onClick={prepare}>Review inputs <ArrowRightIcon size={16}/></button>
        </div>
      </>}
    {working && <small role="status">{working}</small>}
    {error && <small role="alert">{error}</small>}
  </div>
}
