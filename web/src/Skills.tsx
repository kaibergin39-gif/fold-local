import { useEffect, useRef, useState } from 'react'
import { ArrowLeftIcon, CaretRightIcon, LockKeyIcon, MagnifyingGlassIcon, TrashIcon, UploadSimpleIcon, XIcon } from '@phosphor-icons/react'
import { hasSession } from './projectApi'
import { deleteSkill, listSkills, previewSkill, saveSkill, type Skill } from './skillApi'
import './skills.css'

type Props = {
  selected:Skill[]
  custom:Skill[]
  file?:File
  defaults:boolean
  overridden:boolean
  apply:(skills:Skill[]|undefined,signal:AbortSignal)=>Promise<void>
  setCustom:(skills:Skill[])=>void
  forget:(id:string)=>void
  projects:()=>void
  close:()=>void
}

const groups = [
  {prefix:'tab/',label:'This tab'},
  {prefix:'vault/',label:'Encrypted library'},
  {prefix:'superpowers/',label:'Superpowers'},
]
const size = (skill:Skill) => new TextEncoder().encode(skill.instructions).length
const kib = (bytes:number) => bytes>0 && bytes<103 ? '<0.1' : Number((bytes/1024).toFixed(1))
const normalize = (text:string) => text.toLowerCase().replace(/[-_]+/g,' ')

export function Skills({selected,custom,file,defaults,overridden,apply,setCustom,forget,projects,close}:Props) {
  const [library,setLibrary] = useState<Skill[]>([])
  const [ids,setIds] = useState(()=>selected.map(s=>s.id))
  const [query,setQuery] = useState('')
  const [preview,setPreview] = useState<Skill>()
  const [notice,setNotice] = useState('')
  const [confirm,setConfirm] = useState(false)
  const [busy,setBusy] = useState('')
  const [error,setError] = useState('')
  const active = useRef<AbortController | null>(null)
  const input = useRef<HTMLInputElement>(null)
  const search = useRef<HTMLInputElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const origin = useRef<HTMLButtonElement | null>(null)
  const all = [...custom,...library]
  const chosen = ids.map(id=>all.find(s=>s.id===id)).filter(s=>s!==undefined)
  const bytes = chosen.reduce((sum,s)=>sum+size(s),0)
  const shown = all.filter(s=>normalize(s.name+' '+s.description).includes(normalize(query.trim())))
  const inTab = preview?.id.startsWith('tab/')
  const saved = preview?.id.startsWith('vault/')
  const pending = preview && inTab && !custom.some(s=>s.id===preview.id)

  function run(label:string,action:(signal:AbortSignal)=>Promise<void>) {
    active.current?.abort()
    const request = new AbortController()
    active.current = request
    setBusy(label)
    setError('')
    void action(request.signal).catch(e=>{
      if (!request.signal.aborted) setError(e.message || 'Could not open this skill.')
    }).finally(()=>{
      if (!request.signal.aborted) setBusy('')
    })
  }

  async function review(source:File,signal:AbortSignal,available:Skill[]) {
    const {skill} = await previewSkill(source,signal)
    const duplicate = available.find(s=>s.instructions===skill.instructions)
    origin.current = null
    setQuery('')
    setNotice(duplicate ? 'These instructions already exist. Showing the matching skill.' : 'Review these instructions and only select skills you trust.')
    setPreview(duplicate || skill)
  }

  function load(source?:File) {
    run(source ? 'Reading skill…' : 'Opening skills…',async signal=>{
      // Import can replace an in-flight initial load. Finish both steps on the
      // same signal so the built-ins and any saved selections are still present.
      const skills = library.length ? library : (await listSkills(signal)).skills
      signal.throwIfAborted()
      setLibrary(skills)
      if (source) await review(source,signal,[...custom,...skills])
    })
  }

  useEffect(()=>{
    load(file)
    const abort = ()=>active.current?.abort()
    window.addEventListener('fold-vault-lock',abort)
    return ()=>{
      abort()
      window.removeEventListener('fold-vault-lock',abort)
    }
  },[file])

  useEffect(()=>{
    if (preview) heading.current?.focus()
    else if (origin.current?.isConnected) origin.current.focus()
    else search.current?.focus()
  },[preview])

  function back() {
    setPreview(undefined)
    setNotice('')
    setConfirm(false)
    setError('')
  }

  function deselect(id:string) {
    setIds(ids.filter(item=>item!==id))
    setError('')
  }

  function toggle(skill:Skill) {
    if (ids.includes(skill.id)) deselect(skill.id)
    else {
      if (chosen.length>=3) return setError('Choose up to 3 skills. Deselect one to add another.')
      if (bytes+size(skill)>24*1024) return setError('The selected instructions exceed 24 KiB. Choose a smaller combination.')
      if (chosen.some(s=>s.instructions===skill.instructions)) return setError('A selected skill already has these instructions.')
      if (pending) setCustom([skill,...custom])
      setIds([...ids,skill.id])
    }
    back()
  }

  function remove(skill:Skill) {
    run('Removing skill…',async signal=>{
      if (saved) {
        await deleteSkill(skill.id,signal)
        setLibrary(library.filter(s=>s.id!==skill.id))
      } else setCustom(custom.filter(s=>s.id!==skill.id))
      setIds(ids.filter(id=>id!==skill.id))
      forget(skill.id)
      back()
    })
  }

  function save(skill:Skill) {
    run('Saving skill…',async signal=>{
      const {skill:encrypted} = await saveSkill(skill,signal)
      setLibrary([encrypted,...library])
      setIds(ids.map(id=>id===skill.id ? encrypted.id : id))
      if (!pending) {
        setCustom(custom.filter(s=>s.id!==skill.id))
        forget(skill.id)
      }
      setPreview(encrypted)
      setNotice('Saved to your encrypted library.')
    })
  }

  return <section className="skillLibrary" aria-label="Skill library">
    <div className="skillScope">
      {defaults ? <p><b>Default skills</b> stay on in this chat and all new local chats. Other chats with their own selections keep them.</p>
        : <p><b>This chat</b> keeps your selection across replies. Change defaults in Library → Skills.</p>}
      {!defaults && overridden && !preview && <button className="outline" disabled={!!busy}
        onClick={()=>run('Restoring defaults…',signal=>apply(undefined,signal))}>Use defaults</button>}
    </div>
    <div hidden={!!preview}>
      <div className="skillTools">
        <label className="searchbox">
          <MagnifyingGlassIcon/>
          <input ref={search} type="search" aria-label="Search skills" placeholder="Search skills" value={query}
            onChange={e=>setQuery(e.currentTarget.value)}/>
        </label>
        <button className="outline" aria-label="Import skill" title="Import skill" disabled={!!busy} onClick={()=>input.current?.click()}><UploadSimpleIcon/>Import skill</button>
        <input ref={input} type="file" hidden accept=".md,.txt" aria-label="Skill file" onChange={e=>{
          const source = e.currentTarget.files?.[0]
          e.currentTarget.value = ''
          if (source) load(source)
        }}/>
      </div>
      <div className="skillHint">
        <span>SKILL.md, other Markdown or .txt · Up to 32 KiB</span>
        {!hasSession() && <button onClick={projects}><LockKeyIcon size={15}/>Unlock Projects</button>}
      </div>
      <div className="skillList">
        {groups.map(({prefix,label})=>{
          const matches = shown.filter(s=>s.id.startsWith(prefix))
          return matches.length>0 && <div key={prefix} role="group" aria-label={label}>
            <h3>{label} <span>{matches.length}</span></h3>
            {matches.map(s=><div key={s.id} className="skillRow">
              <label>
                <input type="checkbox" checked={ids.includes(s.id)} disabled={!!busy}
                  aria-label={'Select '+s.name} onChange={()=>toggle(s)}/>
              </label>
              <button aria-label={'Preview '+s.name} disabled={!!busy} onClick={e=>{
                origin.current=e.currentTarget
                setError('')
                setPreview(s)
              }}>
                <span><b>{s.name}</b>{s.description && <small>{s.description}</small>}</span>
                <CaretRightIcon size={16}/>
              </button>
            </div>)}
          </div>
        })}
        {!busy && !library.length && <button className="outline" onClick={()=>load(file)}>Retry loading skills</button>}
        {!busy && !!library.length && !shown.length && <p role="status">No matching skills. Try a different name or description.</p>}
      </div>
    </div>
    {preview && <div className="skillReview">
      <button disabled={!!busy} onClick={back}><ArrowLeftIcon size={16}/>Back to skills</button>
      <span>{groups.find(g=>preview.id.startsWith(g.prefix))?.label} · {kib(size(preview))} KiB</span>
      {notice && <small role="status">{notice}</small>}
      <h3 ref={heading} tabIndex={-1}>{preview.name}</h3>
      {preview.description && <small>{preview.description}</small>}
      <pre tabIndex={0} aria-label="Skill instructions">{preview.instructions}</pre>
      {confirm ? <div className="skillConfirm">
        <div>
          <b>{saved ? 'Delete this encrypted skill?' : 'Remove this skill from the tab?'}</b>
          <small>Earlier replies will stay visible in this tab.</small>
        </div>
        <button className="outline" disabled={!!busy} onClick={()=>setConfirm(false)}>Cancel</button>
        <button className="danger" disabled={!!busy} onClick={()=>remove(preview)}>
          {saved?'Confirm deletion':'Confirm removal'}
        </button>
      </div> : <div className="skillManage">
        {inTab && (hasSession()
          ? <button className="outline" disabled={!!busy} onClick={()=>save(preview)}><LockKeyIcon/>Save encrypted</button>
          : <><small>This skill stays in this tab. Unlock Projects to save it encrypted.</small>
            <button disabled={!!busy} onClick={()=>{
              if (pending) setCustom([preview,...custom])
              projects()
            }}><LockKeyIcon size={16}/>Unlock Projects</button></>)}
        {(saved || (inTab && !pending)) && <button className="dangerLink" disabled={!!busy} onClick={()=>setConfirm(true)}>
          <TrashIcon size={16}/>{saved?'Delete skill':'Remove from tab'}
        </button>}
      </div>}
    </div>}
    {!confirm && chosen.length>0 && (!preview || !ids.includes(preview.id)) && <div className="skillPicks">
      {chosen.map(s=><button key={s.id} aria-label={'Deselect '+s.name} onClick={()=>deselect(s.id)} disabled={!!busy}>
        <span className="truncate">{s.name}</span><XIcon size={13}/>
      </button>)}
    </div>}
    {busy && <small role="status">{busy}</small>}
    {error && <p role="alert">{error}</p>}
    {!confirm && <div className="skillFooter">
      <small aria-live="polite">{chosen.length} / 3 skills · {kib(bytes)} / 24 KiB</small>
      {!preview && <button className="outline" onClick={close}>Cancel</button>}
      {preview ? <button className="skillApply" disabled={!!busy} onClick={()=>toggle(preview)}>
        {ids.includes(preview.id)?'Deselect skill':'Select skill'}
      </button> : <button className="skillApply" disabled={!!busy || !library.length || (!chosen.length && !selected.length)}
        onClick={()=>run('Applying skills…',signal=>apply(chosen,signal))}>
        {defaults ? 'Save defaults' : chosen.length || !selected.length ? 'Attach skills' : 'Remove all'}
      </button>}
    </div>}
  </section>
}
