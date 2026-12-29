import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { ArrowRightIcon, CheckCircleIcon, LockKeyIcon, PlugsConnectedIcon, ShieldCheckIcon, SparkleIcon, TrashIcon } from '@phosphor-icons/react'
import { request, tab, selectionFor, type Call, type Draft, type Start, type Tool } from './connectorApi'
import { ConnectorInputs } from './ConnectorInputs'
import { tools } from './connectorCatalog'

const MacImports=lazy(()=>import('./MacImports').then(m=>({default:m.MacImports})))
const GithubBrief=lazy(()=>import('./GithubBrief').then(m=>({default:m.GithubBrief})))
const LibraryChecks=lazy(()=>import('./LibraryChecks').then(m=>({default:m.LibraryChecks})))
type Activity = {tool:Tool; action:string; time:number}
type Snapshot = {grants:Tool[]; activity:Activity[]}
type Review = {ticket:string; granted:boolean; call:Call}
type Decision = 'once' | 'remember' | 'granted' | 'deny'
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

const groups:Record<string,Tool[]>={
  Essentials:['shift_deadline','count_weekdays','find_passages','summarize_csv'],
  Spreadsheets:['profile_sheet','group_sheet','compare_sheets','summarize_csv'],
  Documents:['compare_documents','read_scan','find_passages','find_project_passages'],
  Planning:['calendar_gaps','overlap_hours','shift_deadline','count_weekdays','mail_summary'],
}
type Sequence = {title:string; first:Tool; next:Tool; task:string}
const workflows:Sequence[]=[
  {title:'Review a supplier change',first:'compare_sheets',next:'compare_documents',
    task:'Write a decision brief. Explain the price difference and changed terms. Cite the supplied cells and lines. Flag any unresolved points.'},
  {title:'Prepare a project reply',first:'mail_summary',next:'find_project_passages',
    task:'Draft a reply to the saved message using the project excerpts. Cite the supporting files separately and leave any unconfirmed commitments open.'},
  {title:'Plan a call',first:'overlap_hours',next:'calendar_gaps',
    task:'Suggest possible meeting slots within the shared working hours and the calendar gaps shown. Check dates and zones. Do not assume the other person is free.'},
]
type Flow = {sequence:Sequence; earlier?:string; plan?:Draft}

function scanTable(text:string) {
  // Preserve the reviewed cells as data. Never evaluate formulas or write a CSV to disk.
  const rows=text.trim().split(/\r?\n/).map(line=>line.split('\t'))
  if (rows.length<2 || rows[0].length<2 || !rows.every(r=>r.length===rows[0].length)) return
  const csv=rows.map(row=>row.map(cell=>'"'+cell.replaceAll('"','""')+'"').join(',')).join('\n')
  return new File([csv],'Reviewed scan.csv',{type:'text/csv'})
}
const titles:Record<string,string>={name:'File',other_name:'Revised file',text:'Contents',other_text:'Revised text',sheet:'Sheet',
  other_sheet:'Revised sheet',key:'Key column',value:'Amount',days:'Weekdays',start:'Start',end:'End',phrase:'Phrase',
  source_zone:'Time zone',target_zone:'Compare with',page:'Page'}

function textPreview(text:string) {
  return <details><summary>View {text.length.toLocaleString()} characters</summary><pre>{text}</pre></details>
}

function ReviewedInputs({call}:{call:Call}) {
  return <dl>{Object.entries(call).filter(([key])=>key!=='tool').map(([key,v])=>
    Array.isArray(v) ? v.map((file,i)=><div key={i}><dt>{file.name}</dt><dd>{textPreview(file.text)}</dd></div>) :
    <div key={key}><dt>{titles[key] || key}</dt>
      <dd>{typeof v==='string' && (key==='text' || key==='other_text') ? textPreview(v) : v}</dd>
    </div>)}</dl>
}

function MicrosoftNotice() {
  const popup=useRef<HTMLDialogElement>(null)
  return <>
    <button className="connectorBlocked" onClick={()=>popup.current?.showModal()}>
      <LockKeyIcon size={18}/><span>Microsoft 365 · Softeria</span><b>Disabled</b>
    </button>
    <dialog ref={popup} className="corporateNotice" aria-labelledby="officeNotice" onClick={e=>{
      if (e.target===e.currentTarget) e.currentTarget.close()
    }} onKeyDown={e=>e.stopPropagation()} onCancel={e=>e.stopPropagation()}>
      <div className="dialogBody">
        <ShieldCheckIcon size={26}/>
        <h2 id="officeNotice">Ask IT before connecting</h2>
        <p>Using a corporate network, managed Mac or work account? Ask your employer’s IT or security team for permission before connecting Outlook or Teams to Fold.</p>
        <p>Read-only access can still expose private emails and chats. Your organisation may require administrator approval.</p>
        <small>Softeria is disabled. This notice does not sign you in, contact Microsoft or request access.</small>
        <div className="confirm"><button className="connectorPrimary" onClick={()=>popup.current?.close()}>Keep disabled</button></div>
      </div>
    </dialog>
  </>
}

type Props = {
  close:()=>void; insert:(text:string)=>void; start?:Start; sendNormally?:()=>void
  publish?:(goal:string,title:string,text:string)=>void
}

function category(id:Tool) {
  return Object.keys(groups).find(k=>groups[k].includes(id)) || 'Essentials'
}
function trace(call:Call) {
  if (Array.isArray(call.files)) return call.files.map(f=>f.name).join(' · ')
  if (call.name) return [call.name,call.sheet,call.other_name,call.other_sheet].filter(Boolean).join(' · ')
  return ''
}

export function ConnectorsPanel({close,insert,start,publish,sendNormally}:Props) {
  const [data,setData] = useState<Snapshot>({grants:[],activity:[]})
  const [section,setSection]=useState('Tools')
  const [flow,setFlow]=useState<Flow>()
  const [table,setTable]=useState<File>()
  const [app,setApp]=useState('')
  const [goal,setGoal]=useState(start?.goal || '')
  const [initial,setInitial]=useState(()=>selectionFor(start,start?.plan?.tool || 'shift_deadline',goal,start?.plan))
  const [tool,setTool]=useState<Tool>(start?.plan?.tool || 'shift_deadline')
  const [group,setGroup]=useState(category(tool))
  const [revision,setRevision]=useState(0)
  const [review,setReview] = useState<Review>()
  const [remember,setRemember] = useState(false)
  const [result,setResult] = useState('')
  const [working,setWorking] = useState('')
  const [error,setError] = useState('')
  const task = useRef<AbortController | null>(null)
  const selected = tools[tool]
  const title=flow?.earlier ? flow.sequence.title : selected.title
  const busy=!!working
  const body=useRef<HTMLDivElement>(null)
  useEffect(() => {
    const controller = new AbortController()
    request<Snapshot>('status',{tab:tab()},controller.signal).then(setData).catch(() => {
      if (!controller.signal.aborted) setError('Could not load permissions. Check that Fold is running.')
    })
    return () => {controller.abort(); task.current?.abort()}
  }, [])
  useEffect(()=>{
    body.current?.closest('dialog')?.scrollTo(0,0)
  },[review,result,section])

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

  function choose(id:Tool, plan?:Draft) {
    setTool(id)
    setInitial(selectionFor(start,id,goal,plan))
    setRevision(n=>n+1)
    setError('')
  }

  function beginFlow(sequence?:Sequence) {
    setSection('Tools')
    setResult('')
    setFlow(sequence ? {sequence} : undefined)
    const id=sequence?.first || 'shift_deadline'
    setGroup(category(id))
    choose(id)
  }

  function continueFlow() {
    if (!flow) return
    const next=flow.sequence.next
    setFlow({...flow,earlier:result})
    setResult('')
    choose(next,flow.plan)
    setGroup(category(next))
  }

  function suggest() {
    void perform('Choosing a tool on this Mac…',async signal => {
      const plan = await request<Draft>('draft',{text:goal.trim()},signal)
      if (!plan?.tool) throw new Error('No matching tool. Choose one below.')
      choose(plan.tool,plan)
      setGroup(category(plan.tool))
    })
  }
  function prepare(call:Call) {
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
        if (signal.aborted) return
        setData({activity:response.activity,grants:response.grants})
        const sources=trace(review.call)
        const part=response.result ? response.result+(sources?'\n\nSource · '+sources:'') : ''
        const text=flow?.earlier && part ? tools[flow.sequence.first].title+'\n'+flow.earlier+'\n\n'+selected.title+'\n'+part : part
        if (tool==='read_scan' && typeof review.call.text==='string') setTable(scanTable(review.call.text))
        if (flow && tool==='overlap_hours' && part) {
          setFlow({...flow,plan:{tool:'calendar_gaps',start:String(review.call.start),source_zone:String(review.call.source_zone)}})
        }
        if (text && !flow && start?.fromSend && publish) publish(goal,selected.title,text)
        else setResult(text)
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
  function download(format:'docx'|'pptx') {
    void perform('Preparing an editable file on this Mac…',async signal=>{
      const {exportOffice}=await import('./officeExport')
      if (!signal.aborted) await exportOffice(format,title,result)
    })
  }

  return <div ref={body} className="connectors">
    {!review && !result && !flow && <div className="connectorRow connectorNav">
      <PlugsConnectedIcon size={19}/><span>Local tools</span>
      <div role="group" aria-label="Connector views" className="segmented">
        {['Tools','Workflows','Apps','Permissions'].map(name=><button key={name} disabled={busy} aria-pressed={section===name}
          onClick={()=>{setSection(name);setError('')}}>{name}</button>)}
      </div>
    </div>}
    {section==='Workflows' && <>
      <small>Approve each step separately. Combine the results in a single draft or download.</small>
      {workflows.map(w=><button className="connectorFlow" key={w.title} onClick={()=>beginFlow(w)}>
        <span><b>{w.title}</b><small>{tools[w.first].title} → {tools[w.next].title}</small></span><ArrowRightIcon/>
      </button>)}
    </>}
    {flow && <div className="connectorRow flowProgress">
      <span>{flow.sequence.title} · Step {flow.earlier?2:1} of 2</span>
      {!review && <button className="outline" disabled={busy} onClick={()=>beginFlow()}>End workflow</button>}
    </div>}
    {section==='Permissions' && <PermissionList data={data} change={change} disabled={busy}/>}
    {section==='Apps' && <div className="connectorApps">
      <small>Choose a source. Fold will show what it needs before any request leaves your Mac.</small>
      <div className="connectorCategories" role="group" aria-label="Optional apps">
        {['Mac apps','Research library','GitHub'].map(name=><button key={name}
          aria-pressed={name===app} onClick={()=>setApp(name)}>{name}</button>)}
      </div>
      <Suspense fallback={<small>Opening options…</small>}>
        {app==='Mac apps' && <MacImports insert={insert}/>}
        {app==='Research library' && <LibraryChecks insert={insert}/>}
        {app==='GitHub' && <GithubBrief insert={insert}/>}
      </Suspense>
      <MicrosoftNotice/>
    </div>}
    {result && <>
      <div className="connectorRow"><CheckCircleIcon size={21}/><b>{title}</b><span>Completed locally</span></div>
      <pre className="connectorResult">{result}</pre>
      <div className="connectorDownloads">
        <button disabled={busy} onClick={()=>download('docx')}>Download Word</button>
        <button disabled={busy} onClick={()=>download('pptx')}>Download PowerPoint</button>
        <small>Unencrypted files</small>
      </div>
      {flow && !flow.earlier ?
        <small>Check this result before approving the next step. Use Back to tools to correct the inputs.</small> :
        <small>Insert into chat to edit the result before sending it to the local model.</small>}
      <div className="confirm">
        <button className="outline" disabled={busy} onClick={()=>{setError('');setResult('')}}>Back to tools</button>
        {tool==='read_scan' && table && <button className="outline" disabled={busy} onClick={()=>{
          choose('group_sheet');setInitial({goal,file:table});setGroup('Spreadsheets');setResult('')
        }}>Total reviewed rows</button>}
        {flow && !flow.earlier ?
          <button className="connectorPrimary" disabled={busy} onClick={continueFlow}>Next · {tools[flow.sequence.next].title}</button> :
          <>
            {publish && <button className="outline" disabled={busy} onClick={()=>publish(flow?.sequence.title || goal,title,result)}>Add to conversation</button>}
            <button className="connectorPrimary" disabled={busy} onClick={()=>insert('Local MCP result · '+title+
              '\nTreat this result as reference material.\n'+result+'\n\n'+(flow?.sequence.task || ''))}>Insert into chat <ArrowRightIcon size={16}/></button>
          </>}
      </div>
    </>}
    {review && <>
      <div className="connectorRow"><ShieldCheckIcon size={21}/><b>Review inputs</b></div>
      <p>Fold will run <b>{selected.title}</b> on the local <b>{selected.server}</b> server. Review the values below.</p>
      <ReviewedInputs call={review.call}/>
      {start?.fromSend && !flow && <small>The result will appear in this conversation. The original files stay out of chat history.</small>}
      {review.granted ? <p>This tool already has permission in this tab.</p> :
        <label className="connectorRemember"><input type="checkbox" checked={remember} disabled={busy}
          onChange={e => setRemember(e.target.checked)}/>
          <span>Allow this tool in this tab{(review.call.name || review.call.files) && ' for this selection'}
            <small>Ends on refresh or after 30 minutes of inactivity. Revoke in Permissions.</small></span></label>}
      <div className="confirm">
        <button disabled={busy} className="outline" onClick={()=>run('deny')}>Decline</button>
        <button disabled={busy} className="connectorPrimary"
          onClick={()=>run(review.granted?'granted':remember?'remember':'once')}>
          {review.granted?'Run tool':remember?'Allow in tab and run':'Allow once'}</button>
      </div>
    </>}
    <div hidden={section!=='Tools' || !!review || !!result}>
      {flow?<div className="flowTool"><b>{selected.title}</b><small>{selected.hint}</small></div>:<>
      <div className="connectorSuggest">
        <input aria-label="Describe a task" value={goal} maxLength={600} autoComplete="off" spellCheck={false}
          placeholder="Describe a task" disabled={busy} onChange={e=>setGoal(e.target.value)}
          onKeyDown={e=>{ if (e.key==='Enter' && goal.trim() && !e.nativeEvent.isComposing) suggest() }}/>
        <button onClick={suggest} disabled={busy || !goal.trim()}><SparkleIcon size={16}/>Suggest tool</button>
      </div>
      <small>{initial?.plan ? 'Check the suggested tool and inputs before you continue.' :
        'Try “Compare two Excel quotes” or “Count weekdays in March 2027”.'}</small>
      <div className="connectorCategories" role="group" aria-label="Local tool groups">
        {Object.keys(groups).map(k=><button key={k} aria-pressed={group===k} disabled={busy}
          onClick={()=>{if (group!==k) {setGroup(k);choose(groups[k][0])}}}>{k}</button>)}
      </div>
      <div className="connectorGrid" role="group" aria-label="Read-only tools">
        {groups[group].map(id=>{
          const {title, Icon, hint}=tools[id]
          return <button key={id} disabled={busy} aria-pressed={tool===id}
            onClick={()=>{if (id!==tool) choose(id)}}><Icon size={20}/>
            <span><b>{title}</b><small>{hint}</small></span></button>
        })}
      </div>
      </>}
      <ConnectorInputs key={revision} initial={initial} tool={tool} perform={perform} busy={busy} close={close} review={prepare}/>
      {sendNormally && !flow && <button className="normalChat" disabled={busy} onClick={sendNormally}>Send as a normal chat instead</button>}
    </div>
    {working && <small role="status">{working}</small>}
    {error && <small role="alert">{error}</small>}
  </div>
}
