import { useId, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'

// A single popover pattern for the icon rail and composer, outside the
// scrolling conversation. Keep native button semantics and tab order.
export function WorkspaceMenu({label,description,icon,children,side=false,className=''}:{
  label:string; description?:string; icon:ReactNode; children:ReactNode; side?:boolean; className?:string
}) {
  const [shown,show]=useState(false)
  const trigger=useRef<HTMLButtonElement>(null)
  const surface=useRef<HTMLDivElement>(null)
  const id=useId()
  useLayoutEffect(()=>{
    const button=trigger.current, node=surface.current
    if(!shown||!button||!node)return
    function position(){
      if(!button||!node)return
      if(!button.getClientRects().length){show(false);return}
      const rect=button.getBoundingClientRect()
      const right=side && rect.right+node.offsetWidth+20<innerWidth
      const x=right?rect.right+9:rect.left
      const y=right ? rect.top-6 : rect.top>innerHeight-rect.bottom ? rect.top-node.offsetHeight-7 : rect.bottom+7
      node.style.left=Math.max(10,Math.min(x,innerWidth-node.offsetWidth-10))+'px'
      node.style.top=Math.max(10,Math.min(y,innerHeight-node.offsetHeight-10))+'px'
    }
    const buttons=()=>Array.from(node.querySelectorAll<HTMLButtonElement>('button:not(:disabled)'))
    function key(e:KeyboardEvent){
      if(e.key==='Escape'){
        e.stopPropagation()
        e.preventDefault()
        show(false);button?.focus()
        return
      }
      const list=buttons()
      if(!list.length)return
      const pos=list.findIndex(b=>b===document.activeElement)
      if(e.key==='Tab'&&(e.shiftKey?pos===0:pos===list.length-1)){
        show(false);button?.focus()
        return
      }
      const direction=({ArrowUp:-1,ArrowDown:1} as Record<string,number>)[e.key]
      if(direction){
        e.preventDefault()
        list[(pos+direction+list.length)%list.length]?.focus()
      }
    }
    function outside(e:Event){
      if(!node?.contains(e.target as Node)&&!button?.contains(e.target as Node))show(false)
    }
    const hide=()=>show(false)
    const observer=new ResizeObserver(position)
    observer.observe(node)
    position()
    buttons()[0]?.focus({preventScroll:true})
    document.addEventListener('keydown',key)
    document.addEventListener('pointerdown',outside)
    document.addEventListener('focusin',outside)
    window.addEventListener('resize',position)
    window.addEventListener('scroll',position,true)
    window.addEventListener('fold-vault-lock',hide)
    return ()=>{
      observer.disconnect()
      document.removeEventListener('keydown',key)
      document.removeEventListener('pointerdown',outside)
      document.removeEventListener('focusin',outside)
      window.removeEventListener('resize',position)
      window.removeEventListener('scroll',position,true)
      window.removeEventListener('fold-vault-lock',hide)
    }
  },[shown,side])
  return <>
    <button type="button" className={className} title={label} aria-label={label} aria-expanded={shown}
      aria-controls={shown?id:undefined} ref={trigger} onClick={()=>show(!shown)}>{icon}</button>
    {shown&&createPortal(<div ref={surface} className={'workspaceMenu'+(description?' chatList':'')} role="region" id={id} aria-label={description||label}
      onClick={e=>{
        const target=(e.target as Element).closest('button')
        if(target&&!target.hasAttribute('aria-pressed')){
          show(false)
          if(surface.current?.contains(document.activeElement))trigger.current?.focus({preventScroll:true})
        }
      }}>{children}</div>,document.body)}
  </>
}
