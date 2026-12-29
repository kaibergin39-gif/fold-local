import { useLayoutEffect, useRef, useState, type DragEvent } from 'react'
import { Background, Controls, ControlButton, Handle, MarkerType, Position, ReactFlow, useReactFlow,
  type Node, type NodeProps, type Edge } from '@xyflow/react'
import { ArrowsOutCardinalIcon, ArticleIcon, BrainIcon, CheckCircleIcon, CircleNotchIcon, FileTextIcon, BinocularsIcon, GlobeIcon,
  FolderOpenIcon, GitForkIcon, HandPalmIcon, PlugsConnectedIcon, SealCheckIcon, WarningCircleIcon, type Icon } from '@phosphor-icons/react'
import { canLink, firstStep, height, labels, ports, width, type Graph, type Kind, type Point, type Port, type Step } from './agentGraph'
import type { Trace } from './agentRun'
import { tools } from './connectorCatalog'
import { onlineLabel } from './agentOnline'
import '@xyflow/react/dist/style.css'
import './agentOnline.css'

export const nodeIcons:Record<Kind,Icon>={start:FileTextIcon,write:BrainIcon,project:FolderOpenIcon,decision:GitForkIcon,
  web:GlobeIcon,research:BinocularsIcon,review:HandPalmIcon,specialist:SealCheckIcon,tool:PlugsConnectedIcon,output:ArticleIcon}
export function Glyph({kind}:{kind:Kind}) {
  const Icon=nodeIcons[kind]
  return <span className={'agGlyph ag-'+kind}><Icon weight="duotone" size={20}/></span>
}
const descriptions:Record<Kind,string>={start:'Text or document',write:'Draft or transform',project:'Sources and memory',decision:'Yes or no',
  web:'Search or read a page',research:'Cited report',
  review:'Pause for approval',tool:'Read-only MCP',specialist:'Draft and verify',output:'Finish a path'}
const groups:[string,Kind[]][]=[['Actions',['write','project','tool','specialist']],['Online',['web','research']],['Logic',['decision','review']],['Result',['output']]]
export function Palette({add}:{add:(k:Kind)=>void}) {
  return <div className="agPalette">
    <h2>Add nodes</h2>
    <p>Click to insert or drag onto the canvas.</p>
    {groups.map(([group,items])=><section key={group}><h3>{group}</h3>
      {items.map(k=><button draggable key={k} onDragStart={e=>{
        e.dataTransfer.setData('application/fold-node',k)
        e.dataTransfer.effectAllowed='copy'
      }} onClick={()=>add(k)} aria-label={'Add '+labels[k]}>
        <Glyph kind={k}/><span>{labels[k]}<small>{descriptions[k]}</small></span>
      </button>)}</section>)}
  </div>
}
type CardData={step:Step;caption:string;trace?:Trace}
type CardNode=Node<CardData,'card'>
function Card({data:{step:s,caption,trace},isConnectable}:NodeProps<CardNode>) {
  const state=trace?.status
  return <div className={'agCard ag-'+s.kind+' '+(state||'')}>
    {s.kind!=='start' && <Handle type="target" position={Position.Top} isConnectable={isConnectable}/>}
    <div className="agCardRow">
      <Glyph kind={s.kind}/><div className="agCardName"><small>{labels[s.kind]}</small><b className="truncate">{s.title||'Untitled'}</b></div>
      {state==='done' && <CheckCircleIcon className="agComplete" weight="fill" size={19}/>}
      {state==='running' && <CircleNotchIcon className="agSpin" size={19}/>}
      {state==='error' && <WarningCircleIcon size={19}/>}
    </div>
    <div className="agCaption truncate">{caption}</div>
    {ports(s.kind).map(port=><div key={port} className={'agPort '+port}>
      {port!=='next' && <span>{port==='yes'?'Yes':'No'}</span>}
      <Handle type="source" position={Position.Bottom} id={port} isConnectable={isConnectable}/>
    </div>)}
  </div>
}
const nodeTypes={card:Card}
export const fitOptions={padding:0.14,maxZoom:1.04,duration:170}
type Props={
  graph:Graph; selection:string; source:string;project?:string;locked:boolean;trace:Trace[]
  select:(id:string)=>void;move:(id:string,position:Point,done:boolean)=>void
  link:(from:string,port:Port,to:string)=>void
  add:(kind:Kind,at:Point)=>void;arrange:()=>void;remove:(id:string)=>void
}
export function Canvas({graph,selection,source,project,locked,trace,select,move,link,add,arrange,remove}:Props) {
  const flow=useReactFlow()
  const [picked,setPicked]=useState('')
  const area=useRef<HTMLDivElement>(null)
  useLayoutEffect(()=>{
    // The full-screen dialog starts hidden. Fit to its real dimensions after
    // showModal and whenever an inspector or mobile sheet changes the viewport.
    let frame=0
    const resize=new ResizeObserver(([entry])=>{
      if (!entry.contentRect.width || !entry.contentRect.height) return
      cancelAnimationFrame(frame)
      frame=requestAnimationFrame(()=>void flow.fitView({...fitOptions,duration:0}))
    })
    resize.observe(area.current!)
    return ()=>{resize.disconnect();cancelAnimationFrame(frame)}
  },[flow])
  const first=firstStep(graph)
  const optional=first?.kind==='web' || first?.kind==='research'
  const nodes:CardNode[]=graph.steps.map(s=>{
    const caption={
      start:source.trim() || (optional?'Optional local context':'Add text or a file'),
      write:s.prompt||'Add writing instructions',
      specialist:{meeting:'Meeting and actions',brief:'Executive brief',edit:'Edit a draft'}[s.mode],
      tool:tools[s.tool].title+' · MCP',
      project:project||'Choose a private project',
      web:s.prompt.trim() ? onlineLabel(s) : 'Set a public request',
      research:s.prompt.trim() ? onlineLabel(s) : 'Set a public topic',
      decision:s.rule==='ai'?'AI · Check for evidence':s.rule==='above'?'Number > '+s.prompt:'Contains “'+s.prompt+'”',
      review:s.prompt||'Pause and check the draft',
      output:'Review, copy or download',
    }[s.kind]
    return {id:s.id,position:s.position,type:'card',data:{step:s,caption,trace:trace.find(t=>t.id===s.id)},
      width,height,selected:selection===s.id,ariaLabel:s.title+', '+labels[s.kind]}
  })
  const edges:Edge[]=graph.links.map(l=>{
    const id=l.from+'-'+l.port
    const used=trace.some(t=>t.id===l.from && t.via===l.port)
    const color=used?'#239970':!locked && picked===id?'#3973e5':'#95a7be'
    return {id,source:l.from,sourceHandle:l.port,target:l.to,
      type:'default',style:{stroke:color,strokeWidth:used?2.8:2},interactionWidth:22,
      ariaLabel:'Link from '+graph.steps.find(s=>s.id===l.from)?.title+' to '+graph.steps.find(s=>s.id===l.to)?.title,
      markerEnd:{type:MarkerType.ArrowClosed,color,width:15,height:15}}
  })
  const edge=graph.links.find(l=>l.from+'-'+l.port===picked)
  function drop(e:DragEvent) {
    e.preventDefault()
    const kind=e.dataTransfer.getData('application/fold-node') as Kind
    if (!locked && groups.some(([,items])=>items.includes(kind))) {
      const pos=flow.screenToFlowPosition({x:e.clientX,y:e.clientY})
      add(kind,{x:pos.x-width/2,y:pos.y-height/2})
    }
  }
  function focus(id:string) {setPicked('');select(id)}
  return <div ref={area} className="agCanvas" onDragOver={e=>{e.preventDefault();e.dataTransfer.dropEffect='copy'}} onDrop={drop}
    onKeyDown={e=>{
      if (locked || e.target instanceof HTMLButtonElement) return
      const el=(e.target as HTMLElement).closest('.react-flow__node,.react-flow__edge')
      const id=el?.getAttribute('data-id')
      if (!id) return
      const node=graph.steps.find(s=>s.id===id)
      if (e.key==='Enter'||e.key===' ') {
        e.preventDefault()
        if (node) focus(id)
        else setPicked(id)
      }
      if (e.key==='Backspace'||e.key==='Delete') {
        e.preventDefault()
        const line=graph.links.find(l=>l.from+'-'+l.port===id)
        if (line) link(line.from,line.port,'')
        else if (node && node.kind!=='start') remove(id)
      }
    }}>
    <ReactFlow<CardNode> nodes={nodes} edges={edges} nodeTypes={nodeTypes} nodesDraggable={!locked}
      nodesConnectable={!locked} edgesReconnectable={false} elementsSelectable={!locked}
      onNodeClick={(_,n)=>focus(n.id)} onPaneClick={()=>focus('')} deleteKeyCode={null}
      onEdgeClick={(_,e)=>{select('');setPicked(e.id)}}
      onNodeDrag={(_,n)=>move(n.id,n.position,false)} onNodeDragStop={(_,n)=>move(n.id,n.position,true)}
      onNodesChange={changes=>{for(const c of changes) if(c.type==='position' && c.position && !c.dragging) move(c.id,c.position,true)}}
      onConnect={e=>link(e.source,e.sourceHandle as Port,e.target)}
      isValidConnection={e=>!!e.sourceHandle && canLink(graph,e.source,e.target)}
      fitView fitViewOptions={{...fitOptions,duration:0}} minZoom={0.14} maxZoom={1.8}
      connectionRadius={28} nodesFocusable edgesFocusable multiSelectionKeyCode={null}
      panOnScroll zoomOnScroll={false} zoomOnDoubleClick={false} proOptions={{hideAttribution:true}}>
      <Background gap={20} size={1.2} color="var(--ag-grid)"/>
      <Controls showInteractive={false} orientation="horizontal" fitViewOptions={fitOptions}>
        <ControlButton title="Arrange nodes" aria-label="Arrange nodes" disabled={locked} onClick={arrange}>
          <ArrowsOutCardinalIcon/>
        </ControlButton>
      </Controls>
    </ReactFlow>
    {!locked && edge && <button className="agUnlink" onClick={()=>{link(edge.from,edge.port,'');setPicked('')}}>Disconnect link</button>}
  </div>
}
