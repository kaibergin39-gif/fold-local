import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { ArrowRightIcon, CaretDownIcon, CheckIcon, FolderIcon, LockSimpleIcon, XIcon } from '@phosphor-icons/react'
import { command, hasSession, type ChatScope, type ProjectChoices } from './projectApi'
import './chatContext.css'

type Props = {
  value?: ChatScope
  onChange: (scope?:ChatScope)=>void
  openProjects: ()=>void
  disabled: boolean
  heading?: { files?:number }
}

export function ChatContextPicker({value, onChange, openProjects, disabled,heading}:Props) {
  const id = useId()
  const trigger = useRef<HTMLButtonElement>(null)
  const menu = useRef<HTMLDivElement>(null)
  const [open,setOpen] = useState(false)
  const [choices,setChoices] = useState<ProjectChoices>()
  const [error,setError] = useState('')
  const [includeNotes,setIncludeNotes] = useState(true)
  const memory = value?.memory ?? includeNotes

  function toggle() {
    if (!hasSession()) {openProjects(); return}
    if (!open) {
      setError('')
      setIncludeNotes(value?.memory ?? true)
    }
    setOpen(!open)
  }
  useEffect(()=>{
    if (!open) {setChoices(undefined);return}
    const hide = ()=>setOpen(false)
    window.addEventListener('fold-vault-lock',hide)
    let current=true
    // Ask only for names and counts, never the project contents.
    void command<ProjectChoices>({op:'choices'}).then(data=>{
      if (current) setChoices(data)
    }).catch(err=>{
      if (current) setError(err.message)
    })
    return ()=>{
      current=false
      window.removeEventListener('fold-vault-lock',hide)
    }
  },[open])

  useLayoutEffect(()=>{
    if (disabled) { setOpen(false); return }
    const node=menu.current, button=trigger.current
    if (!node || !button || !open) return
    function position() {
      if (!node || !button) return
      const rect=button.getBoundingClientRect()
      const left=Math.max(12,Math.min(rect.left,window.innerWidth-node.offsetWidth-12))
      const above=rect.top-8-node.offsetHeight
      node.style.left=left+'px'
      node.style.top=Math.max(12,above>=12 ? above : Math.min(rect.bottom+8,window.innerHeight-node.offsetHeight-12))+'px'
    }
    function onKey(e:KeyboardEvent) {
      if (e.key==='Escape') {
        e.preventDefault()
        setOpen(false)
        button?.focus()
      }
    }
    function outside(e:Event) {
      if (!node?.contains(e.target as Node) && !button?.contains(e.target as Node)) setOpen(false)
    }
    position()
    node.querySelector<HTMLButtonElement>('.icon')?.focus({preventScroll:true})
    const observer=new ResizeObserver(position)
    observer.observe(node)
    observer.observe(button)
    window.addEventListener('resize',position)
    window.addEventListener('scroll',position,true)
    document.addEventListener('pointerdown',outside)
    document.addEventListener('focusin',outside)
    document.addEventListener('keydown',onKey)
    return ()=>{
      observer.disconnect()
      window.removeEventListener('resize',position)
      window.removeEventListener('scroll',position,true)
      document.removeEventListener('pointerdown',outside)
      document.removeEventListener('focusin',outside)
      document.removeEventListener('keydown',onKey)
    }
  },[open,disabled])

  const files=heading?.files
  return <div className={'contextPicker'+(heading?' workspacePicker':value?' connected':'')}>
    {heading ? <h1><button ref={trigger} type="button" aria-label="Project" aria-expanded={open}
      aria-controls={open?id:undefined} disabled={disabled} aria-haspopup="dialog" aria-describedby={id+'-summary'}
      title={value ? value.name+' · Change project or personal memory':'Choose a project'} onClick={toggle}>
      <span className="workspaceName"><span className="truncate">{value?.name||'My workspace'}</span><CaretDownIcon size={17} weight="bold"/></span>
      <span className="workspaceSummary" id={id+'-summary'}><LockSimpleIcon size={14}/>
        {value ? (files===undefined?'':files+(files===1?' file':' files')+' · ')+'Memory '+(memory?'on':'off') : 'This tab · Choose a project'}
      </span>
    </button></h1> : <button className={value?'contextActive':'tool'} type="button" ref={trigger} aria-label="Project"
      disabled={disabled} aria-haspopup="dialog" aria-expanded={open} aria-controls={open?id:undefined}
      aria-describedby={value?id+'-label':undefined}
      title={value ? value.name+' · Change project or personal memory' : 'Use a private project in this chat'}
      onClick={toggle}>
      <FolderIcon weight={value?'fill':'regular'} size={value?16:19}/>
      {value ? <><span className="truncate" id={id+'-label'}>{value.name}</span>
        <span className="contextMemory">Memory {memory?'on':'off'}</span><CaretDownIcon size={13}/></> : 'Project'}
    </button>}
    {value && <button className="contextClear" aria-label="Remove project" title="Remove project from this chat"
      disabled={disabled} type="button" onClick={()=>{setOpen(false);onChange()}}><XIcon size={14}/></button>}
    {open && <div ref={menu} className="projectPopover" role="dialog" aria-label="Project context" id={id}>
      <div className="contextHeading"><b>Project context</b>
        <button type="button" className="icon" aria-label="Close project picker" onClick={()=>{setOpen(false);trigger.current?.focus()}}>
          <XIcon size={16}/></button>
      </div>
      <p>Fold uses relevant passages from one project. Replies stay in this tab after you lock the vault.</p>
      {error ? <p role="alert">{error}</p> : !choices ? <p role="status">Finding projects…</p> :
        choices.projects.length===0 ? <p>Create a project and add your first file or memory.</p> : <>
          <div className="contextOptions">
            {choices.projects.map(p=>{
              const active=p.id===value?.id
              const empty=!p.empty && p.files===0 && (p.memories===0 || !memory)
              const counts=p.files+' '+(p.files===1?'file':'files')+' · '+p.memories+' '+(p.memories===1?'memory':'memories')
              return <button type="button" key={p.id} aria-label={p.name} aria-pressed={active} disabled={disabled||empty}
                onClick={()=>{setOpen(false);trigger.current?.focus();onChange({id:p.id,name:p.name,memory})}}>
                <FolderIcon size={18}/><span><b className="truncate">{p.name}</b>
                  <small>{empty ? p.memories ? 'Enable personal memory to use these notes' : 'Add a file or memory first' : counts}</small>
                </span>
                {active && <CheckIcon size={16}/>}
              </button>
            })}
          </div>
          <div className="contextToggle">
            <label htmlFor={id+'-memory'}>Personal memory</label>
            <button type="button" role="switch" id={id+'-memory'} aria-label="Personal memory" aria-checked={memory}
              className="switch" disabled={disabled} onClick={()=>{
                setIncludeNotes(!memory)
                if (value) onChange({...value,memory:!memory})
              }}><span/></button>
          </div>
          <p>{memory?'Include relevant notes saved to this project.':'Use files and saved chats only.'}</p>
          {!choices.semantic && <p>Semantic search is unavailable. Matching by keyword.</p>}
        </>}
      <button className="manageProjects" type="button" onClick={()=>{setOpen(false);openProjects()}}>
        Manage projects<ArrowRightIcon size={14}/></button>
    </div>}
  </div>
}
