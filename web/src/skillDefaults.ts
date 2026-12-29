import {useEffect, useMemo, useState} from 'react'
import {hasSession} from './projectApi'
import {listSkills, saveSkillDefaults, type Skill} from './skillApi'
import {logged} from './activityLog'

// Only public, bundled IDs are stored by the browser. Empty slots preserve the
// order of mixed selections without disclosing any saved skill names or IDs.
const key = 'fold.skillDefaults.v1'
type Slot = Skill | null
const bundled = (id:string) => id.startsWith('superpowers/')
export const savedSkill = (id:string) => id.startsWith('vault/')
const present = (s:Slot):s is Skill => s!==null

function readIds():(string|null)[] {
  try {
    const ids = JSON.parse(localStorage.getItem(key) || '[]')
    if (Array.isArray(ids) && ids.length<=3 && ids.every(id=>id===null || (typeof id==='string' && bundled(id)))) {
      return ids
    }
  } catch { /* Storage may be disabled in a private browser. */ }
  return []
}

function persist(skills:Skill[]) {
  const ids = skills.filter(s=>!s.id.startsWith('tab/')).map(s=>bundled(s.id) ? s.id : null)
  try {
    if (ids.some(Boolean)) localStorage.setItem(key,JSON.stringify(ids))
    else localStorage.removeItem(key)
    return true
  } catch { return false }
}

export function useSkillDefaults(warn:(message:string)=>void) {
  const [initial] = useState(readIds)
  const [slots,setSlots] = useState<Slot[]>([])
  const [restoring,setRestoring] = useState(initial.length>0)

  useEffect(()=>{
    let controller:AbortController | undefined
    function lock() {
      controller?.abort()
      setRestoring(false)
      setSlots(prev=>prev.map(s=>s && savedSkill(s.id) ? null : s))
    }
    async function restore(startup:boolean) {
      controller?.abort()
      controller = new AbortController()
      const {signal} = controller
      setRestoring(true)
      try {
        const {skills,defaults=[]} = await listSkills(signal,true)
        signal.throwIfAborted()
        const find = (id:string|null) => skills.find(s=>s.id===id) ?? null
        const saved = defaults.filter(savedSkill).map(find).filter(present)
        setSlots(prev=>{
          const base = startup ? initial.map(find) : prev
          const queue = [...saved]
          const result = base.map(s=>s && !savedSkill(s.id) ? s : queue.shift() ?? null)
          return [...result,...queue]
        })
      } catch {
        if (!signal.aborted) warn('Could not restore skill defaults. Open Skills to review them.')
      } finally {
        if (!signal.aborted) setRestoring(false)
      }
    }
    const unlock = ()=>void restore(false)
    if (initial.length) void restore(true)
    window.addEventListener('fold-vault-unlock',unlock)
    window.addEventListener('fold-vault-lock',lock)
    return ()=>{
      controller?.abort()
      window.removeEventListener('fold-vault-unlock',unlock)
      window.removeEventListener('fold-vault-lock',lock)
    }
  },[initial,warn])

  // The vault and this browser may have been configured independently while
  // locked. Never send more than the composer shows or exceed the chat budget.
  const active = useMemo(()=>{
    const selected:Skill[]=[]
    let bytes=0
    for (const skill of slots) {
      if (!skill || selected.some(s=>s.id===skill.id || s.instructions===skill.instructions)) continue
      const size = new TextEncoder().encode(skill.instructions).length
      if (selected.length===3 || bytes+size>24*1024) continue
      bytes+=size
      selected.push(skill)
    }
    return selected
  },[slots])
  const limited = active.length < slots.filter(present).length

  async function save(skills:Skill[],signal:AbortSignal) {
    await logged({action:'skills',intent:'update',skills:skills.length},async()=>{
      const ids = skills.map(s=>s.id).filter(savedSkill)
      if (hasSession() || ids.length) await saveSkillDefaults(ids,signal)
      signal.throwIfAborted()
      setSlots(skills)
      if (!persist(skills)) warn('Browser storage is unavailable. Built-in defaults will only last in this tab.')
    },signal)
  }

  function forget(id:string) {
    setSlots(prev=>prev.filter(s=>s?.id!==id))
  }

  function clearTab() {
    setSlots(prev=>prev.filter(s=>s && bundled(s.id)))
  }

  return {active,restoring,limited,save,forget,clearTab}
}
