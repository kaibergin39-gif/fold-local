import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import { ArrowClockwiseIcon, CaretDownIcon, FadersHorizontalIcon, LockSimpleIcon, MagnifyingGlassIcon, TrashIcon, XIcon } from '@phosphor-icons/react'
import { activityNames, describeActivity, getLog, manageLog, searchActivity, statuses, subscribeLog, type Entry, type Mode } from './activityLog'
import { labels } from './agentGraph'
import { tools } from './connectorCatalog'
import { LockForm } from './Projects'
import './activity.css'

const modes={session:'This tab',vault:'Encrypted',paused:'Paused'} as const
function duration(seconds:number) {
  if (seconds<1) return 'Under 1s'
  return seconds<60 ? Math.round(seconds)+'s' : Math.floor(seconds/60)+'m '+Math.floor(seconds%60)+'s'
}

export default function Activity({close}:{close:()=>void}) {
  const state=useSyncExternalStore(subscribeLog,getLog)
  const [stored,setStored]=useState<Entry[]>([])
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  const [search,setSearch]=useState('')
  const [filters,setFilters]=useState(false)
  const [status,setStatus]=useState('')
  const [action,setAction]=useState('')
  const [from,setFrom]=useState('')
  const [to,setTo]=useState('')
  const [clear,setClear]=useState(false)
  const [unlock,setUnlock]=useState(false)
  const [exists,setExists]=useState<boolean>()
  const pending=useRef<AbortController|null>(null)
  const vaultCheck=useRef<AbortController|null>(null)

  async function send(cmd:Parameters<typeof manageLog>[0]) {
    if (pending.current && cmd.op==='list') return
    pending.current?.abort()
    const task=new AbortController()
    pending.current=task
    setBusy(true)
    try {
      const result=await manageLog(cmd,task.signal)
      if (!task.signal.aborted) {
        setStored(result.entries)
        setError('')
        if (cmd.op!=='list') setClear(false)
      }
    } catch (e) {
      if (!task.signal.aborted) setError((e as Error).message)
    } finally {
      if (pending.current===task) {
        pending.current=null
        setBusy(false)
      }
    }
  }
  useEffect(()=>{
    function refresh() {if (getLog().unlocked) void send({op:'list'})}
    function lock() {
      pending.current?.abort()
      setStored([])
      close()
    }
    refresh()
    // Only poll while this panel is visible. Reads never extend vault unlock.
    const timer=setInterval(()=>{if (!document.hidden) refresh()},15000)
    window.addEventListener('fold-activity-saved',refresh)
    window.addEventListener('fold-vault-lock',lock)
    return ()=>{
      clearInterval(timer)
      pending.current?.abort()
      vaultCheck.current?.abort()
      window.removeEventListener('fold-vault-lock',lock)
      window.removeEventListener('fold-activity-saved',refresh)
    }
  },[state.unlocked])

  function choose(mode:Mode) {
    if (mode!=='vault'||state.unlocked) {
      setUnlock(false)
      if (mode!==state.mode) void send({op:'mode',mode})
      return
    }
    setUnlock(true);setError('')
    vaultCheck.current?.abort()
    const task=new AbortController()
    vaultCheck.current=task
    void fetch('/api/projects/status',{signal:task.signal}).then(async res=>{
      if (!res.ok) throw new Error()
      const info=await res.json()
      if (!task.signal.aborted) setExists(info.exists)
    }).catch(()=>{if (!task.signal.aborted) setError('Could not open your vault. Check Fold and try again.')})
  }

  const all=useMemo(()=>[...(state.unlocked?stored:[]),...state.tab]
    .sort((a,b)=>b.created-a.created)
    .map(row=>describeActivity(row,labels,tools)),[state.unlocked,stored,state.tab])
  const entries=searchActivity(all,{search,status,action,from,to})
  const [limit,setLimit]=useState(40)
  useEffect(()=>setLimit(40),[search,status,action,from,to])
  const ids=new Set(stored.map(row=>row.id))
  const filtered=!!(status||action||from||to)
  function reset() {setStatus('');setAction('');setFrom('');setTo('');setSearch('')}
  return <section className="usagePanel">
    <div className="usageMode">
      <div className="usageRow"><b>Recording</b>
        <div className="segmented" role="group" aria-label="Activity recording">
          {(Object.keys(modes) as Mode[]).map(mode=><button type="button" key={mode}
            aria-pressed={mode===state.mode} disabled={busy} onClick={()=>choose(mode)}>
            {mode==='vault' && <LockSimpleIcon size={14}/>}{modes[mode]}</button>)}
        </div>
      </div>
      <small>{state.mode==='vault'?'New entries, including background runs, are saved in your unlocked vault. Fold keeps the latest 500.':
        state.mode==='session'?'The latest 500 entries stay in this tab until you reload, close it or lock Fold. Choose Encrypted to keep future activity.':
          state.unlocked?'Recording is paused. Existing entries remain searchable.':
            'Recording is paused in this tab. Open Encrypted to check saved history and background recording.'}</small>
      <small>Fold records actions and estimated task types. By default, entries exclude prompts, answers, filenames and URLs.</small>
      {state.unlocked && state.mode==='vault' && <div className="usageTitles">
        <label><input type="checkbox" checked={state.titles} disabled={busy} aria-describedby="usageTitleWarning"
          onChange={e=>void send({op:'titles',enabled:e.target.checked,revision:state.revision})}/>
          Include task titles</label>
        <small id="usageTitleWarning">This can save private text. Fold uses up to 80 characters from the first line of a typed chat message, public topic or workflow name as an editable encrypted label. Turning this off keeps existing labels.</small>
      </div>}
    </div>
    {error && <p role="alert">{error}</p>}
    {state.warning && <p role="alert">{state.warning}</p>}
    {unlock && !state.unlocked?<div className="vault">
      <div className="usageRow"><b>Encrypted activity</b><button className="icon" aria-label="Cancel unlock" onClick={()=>setUnlock(false)}><XIcon/></button></div>
      <p>Unlock to see saved entries, then choose Encrypted to record future activity. Existing tab entries stay in this tab.</p>
      {exists===undefined?!error && <small>Checking your vault…</small>:<LockForm exists={exists} onOpen={()=>setUnlock(false)}/>}
    </div>:<>
      <div className="usageRow">
        <label className="searchbox"><MagnifyingGlassIcon size={18}/><input aria-label="Search activity"
          type="search" autoComplete="off" spellCheck={false} placeholder="Search actions, tools, labels…" value={search}
          onChange={e=>setSearch(e.target.value)}/></label>
        <button className="usageButton" aria-expanded={filters} onClick={()=>setFilters(!filters)}><FadersHorizontalIcon size={17}/>Filters{filtered?' •':''}</button>
      </div>
      {filters && <div className="usageFilters">
        <label>Activity<select value={action} onChange={e=>setAction(e.target.value)}>
          <option value="">All activities</option>{Object.entries(activityNames).sort((a,b)=>a[1].localeCompare(b[1])).map(([k,v])=>
            <option key={k} value={k}>{v}</option>)}
        </select></label>
        <label>Outcome<select value={status} onChange={e=>setStatus(e.target.value)}>
          <option value="">All outcomes</option>{Object.entries(statuses).map(([k,v])=><option key={k} value={k}>{v}</option>)}
        </select></label>
        <label>From<input type="date" value={from} max={to||undefined} onChange={e=>setFrom(e.target.value)}/></label>
        <label>Through<input type="date" value={to} min={from||undefined} onChange={e=>setTo(e.target.value)}/></label>
      </div>}
      <div className="usageRow">
        <small aria-live="polite">{entries.length} of {all.length} {all.length===1?'entry':'entries'}</small>
        {(filtered||search) && <button className="usageReset" onClick={reset}>Reset</button>}
        <div className="usagePush"/>
        {state.unlocked && <button className="icon" aria-label="Refresh activity" title="Refresh activity" disabled={busy}
          onClick={()=>void send({op:'list'})}><ArrowClockwiseIcon size={17}/></button>}
        <button className="usageClear" disabled={busy||!all.length} onClick={()=>setClear(true)}><TrashIcon size={16}/>Clear log</button>
      </div>
      {clear && <div className="usageConfirm">
        <b>{state.unlocked?'Clear all tab and encrypted entries, including labels?':'Clear all entries in this tab?'}</b>
        <div className="usageRow"><button className="usageButton" onClick={()=>setClear(false)}>Cancel</button>
          <button className="usageClear" disabled={busy} onClick={()=>void send({op:'clear'})}>Clear all entries</button></div>
      </div>}
      <div className="usageResults" aria-label="Activity results">
        {!entries.length && <p>{all.length?'No matching activity. Try fewer filters.':busy?'Loading activity…':
          'No entries yet. Run a workflow or ask a question, then come back here.'}</p>}
        {entries.slice(0,limit).map(({row,title,time,status,detail,route})=><details key={row.id}>
          <summary>
            <div className="usageRow"><b className="truncate">{row.label||title}</b><span className={'usageStatus '+row.status}>{status}</span>
              <CaretDownIcon size={15}/></div>
            <small>{row.label?title+' · ':''}{time} · {duration(row.seconds)} · {ids.has(row.id)?'Encrypted':'This tab'}</small>
            <small>{detail}</small>
          </summary>
          {route && <div className="usagePath">{route}</div>}
          {ids.has(row.id)?<form className="usageLabel" onSubmit={e=>{
            e.preventDefault()
            void send({op:'label',id:row.id,label:String(new FormData(e.currentTarget).get('label')||'')})
          }}>
            <input key={row.label} name="label" aria-label="Encrypted label" autoComplete="off" spellCheck={false}
              maxLength={80} defaultValue={row.label} placeholder="Optional encrypted label"/>
            <button type="submit" className="usageButton" disabled={busy}>Save label</button>
          </form>:<small>Only encrypted entries can have a searchable label.</small>}
        </details>)}
        {entries.length>limit && <button className="usageButton" onClick={()=>setLimit(limit+40)}>
          Show more entries
        </button>}
      </div>
    </>}
  </section>
}
