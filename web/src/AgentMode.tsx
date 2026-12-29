import { useEffect, useRef, useState } from 'react'
import { ReactFlowProvider, useReactFlow } from '@xyflow/react'
import { CalendarPlusIcon, GlobeIcon, ArrowLeftIcon, ArrowUUpLeftIcon, ArrowUUpRightIcon, BookOpenIcon, CaretDownIcon, CheckIcon, FloppyDiskIcon,
  LockSimpleIcon, PencilSimpleIcon, PlayIcon, PlusIcon, SquareIcon, TrashIcon, XIcon } from '@phosphor-icons/react'
import { Canvas, Palette, fitOptions } from './AgentCanvas'
import { Inspector, Permissions, Running } from './AgentInspector'
import { arrange, canLink, connect, decode, encode, insert, maxSteps, path, ports, remove, step, templates,
  type Graph, type Kind, type Point, type Port, type Step, type Template } from './agentGraph'
import { execute, preflight, type Inputs, type Pause, type Trace } from './agentRun'
import { initialTool } from './AgentTool'
import { tools } from './connectorCatalog'
import { LockForm } from './Projects'
import { command, hasSession, type ProjectChoices } from './projectApi'
import { listSkills, type Skill } from './skillApi'
import { listFlows, saveFlow, deleteFlow, type StoredFlow } from './agentStorage'
import { Modal } from './panels'
import { AgentSchedule } from './AgentSchedule'
import AgentInbox from './AgentInbox'
import { trackAgent } from './activityLog'
import './agentMode.css'

type Props={draft:string;busy:boolean;defaults:Skill[];custom:Skill[];close:()=>void;openDraft:(text:string)=>void}
type Dialog='schedule'|'inbox'|'library'|'save'|'unlock'|'discard'|'branch'
const compact=()=>window.matchMedia('(max-width: 850px)').matches
function inputsFor({graph,sample}:Template) {
  return {source:sample,tools:Object.fromEntries(graph.steps.filter(s=>s.kind==='tool').map(s=>[s.id,initialTool(s.tool)]))}
}
export default function AgentMode(props:Props) {
  return <ReactFlowProvider><Editor {...props}/></ReactFlowProvider>
}

function Editor({draft,busy,defaults,custom,close,openDraft}:Props) {
  const flow=useReactFlow()
  const modal=useRef<HTMLDialogElement>(null)
  const [examples]=useState(templates)
  const [name,setName]=useState(examples[0].name)
  const [savedId,setSavedId]=useState('')
  const [base,setBase]=useState(examples[0])
  const [graph,setGraph]=useState<Graph>(examples[0].graph)
  const [inputs,setInputs]=useState<Inputs>(()=>({...inputsFor(examples[0]),skills:custom}))
  const [projects,setProjects]=useState<ProjectChoices>()
  const [library,setLibrary]=useState<StoredFlow[]>([])
  const [revision,setRevision]=useState(0)
  const [selected,select]=useState(compact()?'':graph.steps[0].id)
  const [palette,setPalette]=useState(false)
  const [dialog,setDialog]=useState<Dialog>()
  const [fromLibrary,setFromLibrary]=useState(false)
  const [deleting,setDeleting]=useState('')
  const [saveName,setSaveName]=useState('')
  const [reading,setReading]=useState(false)
  const [writing,setWriting]=useState(false)
  const [issue,setIssue]=useState('')
  const [notice,setNotice]=useState('')
  const [locked,setLocked]=useState(!hasSession())
  const [exists,setExists]=useState<boolean>()
  const [mode,setMode]=useState<'edit'|'preview'|'run'>('edit')
  const [trace,setTrace]=useState<Trace[]>([])
  const [error,setError]=useState('')
  const [output,setOutput]=useState('')
  const [running,setRunning]=useState(false)
  const [pending,setPending]=useState<Pause>()
  const [past,setPast]=useState<Graph[]>([])
  const [future,setFuture]=useState<Graph[]>([])
  const [touched,setTouched]=useState(false)
  const beforeMove=useRef<Graph|null>(null)
  const loading=useRef<AbortController|null>(null)
  const runner=useRef<AbortController|null>(null)
  const answer=useRef<(value:string)=>void>(undefined)
  const discard=useRef<()=>void>(undefined)
  const branch=useRef<Kind>('write')
  const selection=graph.steps.find(s=>s.id===selected)
  const dirty=name!==base.name || encode(graph)!==encode(base.graph)
  const interactiveBrowser=graph.steps.some(s=>s.browser)
  const editing=mode==='edit'
  const hasPrivate=graph.steps.some(s=>s.kind==='project'||s.skills.some(id=>id.startsWith('vault/')))
  const status=issue||notice
  function fit() {
    requestAnimationFrame(()=>void flow.fitView(fitOptions))
  }
  useEffect(()=>{
    const dialog=modal.current!
    dialog.showModal()
    const invalidate=()=>close()
    window.addEventListener('fold-project-change',invalidate)
    return ()=>{
      window.removeEventListener('fold-project-change',invalidate)
      runner.current?.abort()
      loading.current?.abort()
      dialog.close()
    }
  },[])
  useEffect(()=>{
    const timer=setTimeout(()=>setNotice(''),3200)
    return ()=>clearTimeout(timer)
  },[notice])
  useEffect(()=>{
    const controller=new AbortController(), {signal}=controller
    const warn=(e:unknown)=>{if (!signal.aborted) setIssue((e as Error).message)}
    void listSkills(signal).then(({skills})=>setInputs(prev=>({...prev,skills:[...custom,...skills]}))).catch(warn)
    if (!locked) {
      void command<ProjectChoices>({op:'choices'}).then(items=>{if (!signal.aborted) setProjects(items)}).catch(warn)
      void listFlows(signal).then(items=>setLibrary(prev=>[
        ...prev,...items.filter(item=>!prev.some(saved=>saved.id===item.id)),
      ])).catch(warn)
    } else {
      void fetch('/api/projects/status',{signal}).then(r=>r.json()).then(data=>setExists(data.exists)).catch(warn)
    }
    return ()=>controller.abort()
  },[locked])
  function remember(old:Graph) {
    setPast(p=>[...p.slice(-39),old])
    setFuture([])
  }
  function changeGraph(next:Graph,layout=false) {
    if (!editing) return
    setIssue('')
    remember(graph)
    setGraph(next)
    if (layout) fit()
  }
  function restore(next:Graph) {
    setIssue('')
    setInputs(prev=>{
      const values={...prev.tools}
      for (const n of next.steps) if (n.kind==='tool' && values[n.id]?.tool!==n.tool) values[n.id]=initialTool(n.tool)
      return {...prev,tools:values}
    })
    setGraph(next)
    if (!next.steps.some(s=>s.id===selected)) select('')
    fit()
  }
  function undo(redo=false) {
    const stack=redo?future:past
    if (!stack.length || !editing) return
    if (redo) {setFuture(stack.slice(0,-1));setPast(prev=>[...prev,graph])}
    else {setPast(stack.slice(0,-1));setFuture(prev=>[...prev,graph])}
    restore(stack.at(-1)!)
  }
  function patch(changes:Partial<Step>) {
    changeGraph({...graph,steps:graph.steps.map(n=>n.id===selected?{...n,...changes}:n)})
  }
  function move(id:string,position:Point,done:boolean) {
    if (!editing) return
    if (!done && !beforeMove.current) beforeMove.current=graph
    const next={...graph,steps:graph.steps.map(n=>n.id===id?{...n,position}:n)}
    if (done) {
      const old=beforeMove.current??graph
      beforeMove.current=null
      if (encode(old)!==encode(next)) remember(old)
    }
    setGraph(next)
  }
  function link(from:string,port:Port,to:string) {
    if (to && !canLink(graph,from,to)) return
    changeGraph(connect(graph,from,port,to))
  }
  function visit(id:string) {
    if (editing) {select(id);setPalette(false);setIssue('')}
  }
  function add(kind:Kind,at?:Point,onPort?:Port) {
    if (graph.steps.length>=maxSteps) {setIssue('Use at most '+maxSteps+' nodes per workflow.');return}
    const node=step(kind)
    let after=at?undefined:selection
    if (after?.kind==='output') {
      const incoming=graph.links.filter(l=>l.to===after!.id)
      if (incoming.length===1 && kind!=='output') {
        after=graph.steps.find(n=>n.id===incoming[0].from)
        onPort=incoming[0].port
      } else after=undefined
    }
    if (!onPort && after?.kind==='decision') {
      branch.current=kind
      setDialog('branch')
      return
    }
    const port=onPort||'next'
    if (kind==='output' && after && path(graph,after.id,port)) after=undefined
    if (!at && !after) {
      node.position={x:Math.max(...graph.steps.map(n=>n.position.x))+305,y:graph.steps[0].position.y}
      setNotice('Drag between the dots or choose a connection in node settings.')
    }
    if (at) node.position=at
    changeGraph(insert(graph,node,after,port),!at)
    if (kind==='tool') setInputs(prev=>({...prev,tools:{...prev.tools,[node.id]:initialTool(node.tool)}}))
    visit(node.id)
  }
  function deleteNode(id:string) {
    if (graph.steps.find(n=>n.id===id)?.kind==='start') return
    changeGraph(remove(graph,id))
    select('')
    setInputs(prev=>{const values={...prev.tools};delete values[id];return {...prev,tools:values}})
  }
  function guard(next:()=>void) {
    if (running || touched || dirty) {discard.current=next;setDialog('discard')}
    else next()
  }
  function dismiss() {
    if (writing) return
    setDeleting('');setDialog(undefined)
  }
  function open(item:Template,id='') {
    guard(()=>{
      setTrace([]);setError('');setOutput('');setIssue('');setNotice('')
      setRevision(value=>value+1)
      setSavedId(id);setName(item.name);setBase(item);setGraph(item.graph)
      setPast([]);setFuture([]);setTouched(false);setPalette(false);setMode('edit')
      setInputs(prev=>({...inputsFor(item),skills:prev.skills}))
      select(compact()?'':item.graph.steps.find(s=>s.kind==='start')!.id)
      dismiss();fit()
    })
  }
  function showSave() {
    setSaveName(name);setIssue('');setDialog('save')
  }
  async function store(action:'save'|'copy'|'delete',id?:string) {
    if (writing) return
    const controller=new AbortController()
    loading.current=controller
    setWriting(true);setIssue('')
    try {
      if (action==='delete' && id) {
        await deleteFlow(id,controller.signal)
        setLibrary(prev=>prev.filter(item=>item.id!==id))
        if (id===savedId) setSavedId('')
        setDeleting('');setNotice('Workflow deleted.')
      } else {
        const saved=await saveFlow({id:action==='copy'?'':savedId,name:saveName.trim(),graph:encode(graph)},controller.signal)
        setName(saved.name);setSavedId(saved.id)
        setBase({...base,name:saved.name,graph})
        setLibrary(prev=>[saved,...prev.filter(item=>item.id!==saved.id)])
        setDialog(undefined);setNotice('Workflow saved in your vault.')
      }
    } catch (e) {if (!controller.signal.aborted) setIssue((e as Error).message)}
    finally {loading.current=null;setWriting(false)}
  }
  function schedule() {
    if (interactiveBrowser) return
    const fault=preflight(graph,inputs)
    setPalette(false)
    if (fault) {select(fault.id);setIssue(fault.error);return}
    const tab=graph.steps.find(s=>s.skills.some(id=>id.startsWith('tab/')))
    if (tab) {select(tab.id);setIssue('Replace tab-only skills with library skills before scheduling.');return}
    setIssue('');setDialog('schedule')
  }
  function preview() {
    const fault=preflight(graph,inputs)
    setPalette(false)
    if (fault) {select(fault.id);setIssue(fault.error);return}
    setIssue('');setMode('preview')
    fit()
  }
  function end() {
    setMode('edit');setError('');setOutput('');setTrace([])
    fit()
  }
  async function run() {
    if (runner.current || busy) return
    setMode('run');setTrace([]);setOutput('');setError('')
    const controller=new AbortController()
    const {signal}=controller
    runner.current=controller
    const timer=setTimeout(()=>controller.abort('Time limit reached. Try a shorter workflow.'),graph.steps.some(s=>s.kind==='research')?1800000:600000)
    const log=trackAgent(graph,inputs.project?.memory,name)
    setRunning(true)
    try {
      const result=await execute(graph,inputs,signal,{
        update:row=>{
          log.step(row)
          if (!signal.aborted) setTrace(prev=>[...prev.filter(r=>r.id!==row.id),row])
        },
        pause:request=>new Promise((resolve,reject)=>{
          signal.throwIfAborted()
          const abort=()=>reject(signal.reason)
          signal.addEventListener('abort',abort,{once:true})
          answer.current=value=>{
            signal.removeEventListener('abort',abort)
            answer.current=undefined
            setPending(undefined)
            resolve(value)
          }
          setPending(request)
        }),
      })
      signal.throwIfAborted()
      log.finish('completed')
      setOutput(result)
    } catch (e) {
      log.finish(signal.aborted?'stopped':'failed')
      const message=signal.aborted?typeof signal.reason==='string'?signal.reason:'Stopped. No further steps will run.':(e as Error).message
      setTrace(prev=>prev.map(t=>t.status==='running'?{...t,status:'error',message:'Stopped'}:t))
      setError(message)
    } finally {
      clearTimeout(timer)
      runner.current=null;answer.current=undefined
      setPending(undefined);setRunning(false)
    }
  }
  const stop=()=>runner.current?.abort()
  const unlockForm=exists===undefined?<p>Opening your vault…</p>:
    <div className="vault"><LockForm exists={exists} onOpen={()=>{setLocked(false);if(dialog==='unlock')setDialog(fromLibrary?'library':undefined)}}/></div>
  const showRight=!editing||!!selection
  const editingActive=editing && !dialog
  return <dialog className="agEditor" ref={modal} aria-label="Agent mode" onCancel={e=>{
    e.preventDefault()
    if (dialog) return
    if (palette) setPalette(false)
    else if (mode==='preview') end()
    else if (selection && editing) visit('')
    else guard(close)
  }} onKeyDown={e=>{
    if (!editingActive || !(e.metaKey||e.ctrlKey)) return
    if (e.key.toLowerCase()==='s') {e.preventDefault();showSave()}
    if (e.key.toLowerCase()==='z' && !(e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement)) {e.preventDefault();undo(e.shiftKey)}
  }}>
    <div className="agBar">
      <button className="agBack" onClick={()=>guard(close)} title="Return to Fold" aria-label="Return to Fold">
        <ArrowLeftIcon size={18}/><img alt="" src="/fold.png"/><span>Agent mode</span>
      </button>
      <span className="agDivider"/>
      <label className="agName">
        <input aria-label="Workflow name" value={name} onChange={e=>setName(e.target.value)}
          disabled={!editing} maxLength={80} placeholder="Untitled workflow"/>
        {editing && <PencilSimpleIcon size={15}/>}
      </label>
      <div className="agActions">
        {editing?<>
          <button className="icon agUndo" disabled={!past.length} aria-label="Undo" title="Undo" onClick={()=>undo()}><ArrowUUpLeftIcon/></button>
          <button className="icon agUndo" disabled={!future.length} aria-label="Redo" title="Redo" onClick={()=>undo(true)}><ArrowUUpRightIcon/></button>
          <span className="agDivider"/>
          <button className="agPlain" aria-label="Workflow library" title="Workflow library" onClick={()=>{setIssue('');setDialog('library')}}>
            <BookOpenIcon/><span>Library</span><CaretDownIcon size={13}/>
          </button>
          <button className="agPlain" aria-label="Save workflow" title="Save workflow" onClick={showSave}><FloppyDiskIcon/><span>Save</span></button>
          <button className="agPlain" aria-label="Schedule workflow"
            title={interactiveBrowser?'Choose Text only in all page readers to schedule this workflow.':'Schedule or run in background'}
            onClick={schedule} disabled={reading||interactiveBrowser}><CalendarPlusIcon/><span>Schedule</span></button>
          <button className="agPrimary" onClick={preview} aria-label="Run workflow" disabled={busy||reading} title={busy?'Wait for the current response to finish.':'Review and run'}>
            <PlayIcon weight="fill" size={15}/>Run<span> workflow</span>
          </button>
        </>:running?<button className="agSecondary" onClick={stop}><SquareIcon weight="fill" size={13}/>Stop</button>:
          <button className="agSecondary" onClick={end}>Edit workflow</button>}
      </div>
    </div>
    <div className="agWorkspace">
      {editing && <div className={'agLeft'+(palette?' agVisible':'')}><Palette add={add}/></div>}
      <Canvas graph={graph} selection={editing?selected:trace.at(-1)?.id||''} source={inputs.source} project={inputs.project?.name}
        locked={!editing} trace={trace} select={visit} move={move} link={link} add={add} remove={deleteNode}
        arrange={()=>changeGraph(arrange(graph),true)}/>
      {editing && <button className="agShow" aria-label="Toggle node palette" onClick={()=>setPalette(!palette)}>{palette?<XIcon/>:<PlusIcon/>}</button>}
      {showRight && !palette && <section className={'agRight'+(editing?'':' agRun')} aria-label={editing?'Node settings':'Workflow run'}>
        {issue && <div role="alert" className="agFault">{issue}</div>}
        {editing && selection?<Inspector onBusy={setReading} key={revision+'-'+selection.id} step={selection} graph={graph} inputs={inputs}
          defaults={defaults} draft={draft} patch={patch} projects={projects}
          change={values=>{setTouched(true);setInputs(prev=>({...prev,...values}));setIssue('')}}
          remove={()=>deleteNode(selection.id)} close={()=>visit('')} visit={visit} link={link} unlock={()=>{setFromLibrary(false);setDialog('unlock')}}/>:
          mode==='preview'?<>
            <Permissions graph={graph} inputs={inputs}/>
            <div className="agFoot"><button className="agSecondary" onClick={end}>Cancel</button>
              <button className="agPrimary" onClick={()=>void run()} disabled={busy}><PlayIcon weight="fill" size={14}/>Approve and run</button></div>
          </>:<Running {...{trace,graph,pending,stop,output,error}} active={running} resume={value=>answer.current?.(value)} edit={end}
            openDraft={hasPrivate || output.length>24000?undefined:()=>guard(()=>openDraft(output))}/>}
      </section>}
    </div>
    <div className="agStatus">
      {graph.steps.some(s=>s.kind==='web'||s.kind==='research')?<><GlobeIcon size={15}/><span>Online steps</span></>:<><LockSimpleIcon size={15}/><span>On this Mac</span></>}<span className="agStat">{graph.steps.length} nodes</span>
      {!dialog && status?<span className="truncate" role={issue?'alert':'status'}>{status}</span>:
        <span className="truncate">{editing?'Drag between dots to connect nodes.':running?'Following the highlighted path.':'Review the steps on the canvas.'}</span>}
      <span className="agSaveState">{dirty?'Unsaved changes':savedId?'Saved in vault':'Template'}</span>
    </div>
    {dialog==='inbox' && <Modal heading="Agent Inbox" close={dismiss} wide><AgentInbox/></Modal>}
    {dialog && dialog!=='inbox' && <Modal heading={{schedule:'Schedule workflow',library:'Workflow library',save:'Save workflow',unlock:'Unlock vault',discard:'Leave this workflow?',branch:'Choose a branch'}[dialog]}
      wide={dialog==='schedule'} close={dismiss}>
      <div className="agDialog">
        {issue && <p role="alert">{issue}</p>}
        {dialog==='library' && <>
          <div className="agTemplates">{examples.map(item=><button key={item.name} onClick={()=>open(item)}>
            <span><b>{item.name}</b><small>{item.description}</small></span><PlusIcon size={17}/></button>)}</div>
          <h3>Saved in your vault</h3>
          {locked?<button className="agSecondary" onClick={()=>{setFromLibrary(true);setDialog('unlock')}}><LockSimpleIcon/>Unlock vault</button>:
            library.length?library.map(entry=><div className="agSaved" key={entry.id}>
              {deleting===entry.id?<>
                <b className="truncate">Delete {entry.name}?</b>
                <button disabled={writing} onClick={()=>setDeleting('')}>Cancel</button>
                <button disabled={writing} onClick={()=>void store('delete',entry.id)}>Delete</button>
              </>:<><button className="truncate" disabled={writing} onClick={()=>{
                try {open({name:entry.name,graph:decode(entry.graph,Object.keys(tools)),sample:'',description:''},entry.id)}
                catch (e) {setIssue((e as Error).message)}
              }}>{entry.name}</button>
              <button className="icon" aria-label={'Delete '+entry.name} onClick={()=>setDeleting(entry.id)}><TrashIcon size={16}/></button></>}
            </div>):<small>Save a workflow to reuse its instructions and connections.</small>}
        </>}
        {dialog==='save' && (locked?unlockForm:<>
          <label className="agField">Workflow name<input maxLength={80} value={saveName} onChange={e=>setSaveName(e.target.value)}/></label>
          <p>Fold encrypts the layout, node names, instructions, rules, tool choices and library skill references. Each run needs fresh inputs and project access.</p>
          {graph.steps.some(s=>s.skills.some(id=>id.startsWith('tab/'))) && <p>Reattach tab-only skills when you reopen this workflow.</p>}
          <div className="agFoot">
            {savedId && <button disabled={writing||!saveName.trim()} className="agSecondary" onClick={()=>void store('copy')}>Save a copy</button>}
            <button disabled={writing||!saveName.trim()} className="agPrimary" onClick={()=>void store('save')}><CheckIcon size={15}/>Save in vault</button>
          </div>
        </>)}
        {dialog==='schedule' && (locked?unlockForm:<AgentSchedule {...{name,graph,inputs,writing,setWriting}} open={()=>setDialog('inbox')}/>)}
        {dialog==='unlock' && unlockForm}
        {dialog==='discard' && <>
          <p>{running?'This will stop the current run. ':''}Unsaved edits, inputs and run history will be cleared.</p>
          <div className="agFoot"><button className="agSecondary" onClick={dismiss}>Stay</button>
            <button className="agPrimary" onClick={()=>{stop();dismiss();discard.current?.()}}>Leave workflow</button></div>
        </>}
        {dialog==='branch' && <><p>Which path should contain this new node?</p>
          <div className="agFoot">{ports('decision').map(port=><button key={port} className="agSecondary"
            onClick={()=>{dismiss();add(branch.current,undefined,port)}}>{port==='yes'?'Yes path':'No path'}</button>)}</div></>}
      </div>
    </Modal>}
  </dialog>
}
