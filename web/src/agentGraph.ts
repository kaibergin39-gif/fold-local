import type { Tool } from './connectorCatalog'
import type { BrowserOptions } from './client'

export const kinds = ['start','write','project','tool','specialist','web','research','decision','review','output'] as const
export type Kind = typeof kinds[number]
export type Port = 'next'|'yes'|'no'
export type Point = {x:number;y:number}
export type Step = BrowserOptions & {
  id:string; position:Point; kind:Kind; title:string; prompt:string
  skills:string[]; tool:Tool; incoming?:boolean; mode:'meeting'|'brief'|'edit'; rule:'ai'|'contains'|'above'
  webMode?:'search'|'page'; searches?:number; pages?:number
}
export type Link = {from:string;port:Port;to:string}
export type Graph = {steps:Step[];links:Link[]}
export type Template = {name:string;description:string;graph:Graph;sample:string}
export const maxSteps = 20
export const width = 246
export const height = 100
export const labels:Record<Kind,string> = {
  start:'Input',write:'AI writer',project:'Ask project',tool:'Local tool',specialist:'Specialist',
  web:'Web browsing',research:'Deep Research',decision:'Decision',review:'Human review',output:'Output',
}
export function ports(kind:Kind):Port[] {
  return kind==='decision' ? ['yes','no'] : kind==='output' ? [] : ['next']
}
export function step(kind:Kind,title=labels[kind],prompt='',values:Partial<Step>={}):Step {
  const online=kind==='web'?{webMode:'search' as const}:kind==='research'?{searches:2,pages:4}:{}
  return {id:crypto.randomUUID(),kind,title,prompt,position:{x:0,y:0},rule:'ai',mode:'brief',skills:[],tool:'count_weekdays',...online,...values}
}
export function path(graph:Graph,id:string,port:Port) {
  return graph.links.find(l=>l.from===id && l.port===port)?.to
}
export function firstStep(graph:Graph) {
  const start=graph.steps.find(s=>s.kind==='start')
  const id=start && path(graph,start.id,'next')
  return graph.steps.find(n=>n.id===id)
}
export function connect(graph:Graph,from:string,port:Port,to:string):Graph {
  const links=graph.links.filter(l=>l.from!==from || l.port!==port)
  if (to) links.push({from,port,to})
  return {...graph,links}
}
export function canLink(graph:Graph,from:string,to:string):boolean {
  const seen=new Set<string>()
  function reaches(id:string):boolean {
    if (id===from) return true
    if (seen.has(id)) return false
    seen.add(id)
    return graph.links.some(l=>l.from===id && reaches(l.to))
  }
  return !reaches(to) && graph.steps.some(s=>s.id===from && s.kind!=='output') && graph.steps.some(s=>s.id===to && s.kind!=='start')
}
export function validate(graph:Graph):{id:string;error:string}|undefined {
  if (graph.steps.length>maxSteps) return {id:'',error:'Use at most '+maxSteps+' nodes.'}
  const start=graph.steps.find(s=>s.kind==='start')
  if (!start) return {id:'',error:'Add an input to start this workflow.'}
  const seen=new Set<string>()
  function visit(step:Step):{id:string;error:string}|undefined {
    if (seen.has(step.id)) return
    seen.add(step.id)
    for (const port of ports(step.kind)) {
      const id=path(graph,step.id,port)
      const next=graph.steps.find(s=>s.id===id)
      if (!next) return {id:step.id,error:'Connect '+step.title+(port==='next'?'':' · '+port)+' to another node.'}
      if (!canLink(graph,step.id,id!)) return {id:step.id,error:'Remove the loop at '+step.title+'.'}
      const problem=visit(next)
      if (problem) return problem
    }
  }
  const problem=visit(start)
  if (problem) return problem
  const stray=graph.steps.find(s=>!seen.has(s.id))
  if (stray) return {id:stray.id,error:'Connect or remove the unused node “'+stray.title+'”.'}
}

// Longest path places a shared destination below both arms. Visit Yes first for stable ordering.
export function arrange(graph:Graph):Graph {
  const depth=new Map<string,number>()
  function row(step:Step,d:number) {
    if ((depth.get(step.id)??-1)>=d || d>=maxSteps) return
    depth.set(step.id,d)
    for (const port of ports(step.kind)) {
      const target=path(graph,step.id,port)
      const next=graph.steps.find(s=>s.id===target)
      if (next) row(next, d+1)
    }
  }
  graph.steps.filter(s=>!graph.links.some(l=>l.to===s.id)).forEach(s=>row(s,0))
  return {...graph,steps:graph.steps.map(s=>{
    const level=depth.get(s.id)
    if (level===undefined) return s
    const peers=[...depth.keys()].filter(id=>depth.get(id)===level)
    // Leave the opposite lane open where an arm skips one or more rows.
    const bypass=graph.links.find(l=>l.port!=='next' && depth.get(l.from)!<level && depth.get(l.to)!>level)
    const lane=bypass ? (bypass.port==='no'?-1:1)*(peers.length/2) : 0
    const x=(peers.indexOf(s.id)-(peers.length-1)/2+lane)*(width+78)
    return {...s,position:{x,y:level*(height+73)}}
  })}
}
export function insert(graph:Graph,node:Step,after?:Step,port:Port='next') {
  let next={...graph,steps:[...graph.steps,node]}
  if (!after) return next
  const target=path(graph,after.id,port)
  next=connect(next,after.id,port,node.id)
  if (target) for (const out of ports(node.kind)) next=connect(next,node.id,out,target)
  return arrange(next)
}
export function remove(graph:Graph,id:string):Graph {
  const next=path(graph,id,'next')
  const links=graph.links.filter(l=>l.from!==id && (l.to!==id || next))
  return {steps:graph.steps.filter(s=>s.id!==id),links:links.map(l=>l.to===id?{...l,to:next!}:l)}
}
function chain(...steps:Step[]):Graph {
  const links:Link[]=steps.slice(1).flatMap((s,i)=>ports(steps[i].kind).map(port=>({from:steps[i].id,to:s.id,port})))
  return arrange({steps,links})
}
export function templates():Template[] {
  const start=step('start','Meeting notes')
  const decision=step('decision','Open questions?','Do the notes explicitly mention any unresolved questions or pending decisions?')
  const follow=step('write','Draft follow-up','Draft a concise follow-up email. List confirmed actions, owners and deadlines exactly as given. Ask the outstanding questions. Do not invent details.')
  const recap=step('write','Write recap','Write a short team recap of the confirmed decisions and next actions. Keep owners and deadlines exactly as given.')
  const out=step('output','Final draft')
  const meeting=chain(start,decision)
  let graph={...meeting,steps:[start,decision,follow,recap,out]}
  for (const [port,s] of [['yes',follow],['no',recap]] as const) {
    graph=connect(connect(graph,decision.id,port,s.id),s.id,'next',out.id)
  }
  let supplier=chain(step('start','Review brief'),step('tool','Compare quotes','',{tool:'compare_sheets'}),
    step('decision','Above threshold?','500',{rule:'above'}),
    step('write','Supplier reply',[
      'Write only two sections in plain text.',
      'Internal review — up to four bullets. Use the exact net change and main line changes with cell or line references. Preserve units. Never invent a currency.',
      'Supplier email — write a greeting, a thank you, up to two questions, and a sign-off. Keep every figure, filename, citation and line number in the internal review only.',
      'Ask what drove the changes, naming the affected items. Start the question with “What drove”. When a terms comparison identifies a newly excluded service, ask for a separate price for that service. Otherwise leave terms out.',
      'Keep the email under 80 words with no numbers, no requests for confirmation and no commitment.',
    ].join('\n')),
    step('review','Check figures'),step('output','Reviewed reply'))
  supplier=insert(supplier,step('tool','Compare terms','',{tool:'compare_documents'}),supplier.steps[2],'yes')
  return [
    {name:'Meeting follow-up',description:'Route open questions to a follow-up email, or write a recap.',sample:'We agreed to move on Saturday. Anika will share the floor plan on Tuesday. Jacob will book the freight lift by Friday. One question remains open. Which loading entrance should we use?',graph:arrange(graph)},
    {name:'Supplier review',description:'Compare two quotes, check the terms and review a reply.',
      sample:'Review revised costs and any supplied changes to terms.',
      graph:supplier},
    {name:'Project update',description:'Retrieve project evidence, check it and draft a weekly update.',
      sample:'Prepare this week’s update for the team. Keep it under 120 words.',
      graph:chain(step('start','Audience and style'),step('project','Check the project','Summarize project progress and outstanding commitments. Include source references and distinguish plans from completed work.'),
        step('review','Verify sources'),step('write','Write the update','Write a weekly update with Done, Blocked and Next sections. Preserve names, deadlines and references. Flag anything not supported.'),
        step('output','Weekly update'))},
    {name:'Working days',description:'Try a read-only MCP tool without needing the model.',sample:'',
      graph:chain(step('start'),step('tool','Count weekdays'),step('output','Date report'))},
    {name:'Web briefing',description:'Read a public page and inspect a cited summary.',sample:'',
      graph:chain(step('start','Local notes'),step('web','Public lookup','https://en.wikipedia.org/wiki/Apollo_11',{webMode:'page'}),
        step('output','Cited briefing'))},
    {name:'Explore a site',description:'Follow relevant links with Agent Browser and review the evidence.',sample:'',
      graph:chain(step('start','Local notes'),step('web','Explore documentation','https://docs.python.org/3/',
        {webMode:'page',browser:'navigate',focus:'Compare the tutorial and standard library reference. Cite both documents.'}),
        step('review','Check sources','Check that the linked pages support the comparison.'),
        step('output','Cited comparison'))},
    {name:'Deep Research report',description:'Compare public sources within a budget and check the report.',sample:'',
      graph:chain(step('start','Local notes'),step('research','Compare sources','How do MLX and Core ML compare for on-device machine learning on Apple silicon?'),
        step('review','Check the report','Review the cited findings and any gaps in the evidence. Edit the report before continuing.'),
        step('output','Reviewed report'))},
    {name:'Blank workflow',description:'Start with an input and output. Insert your own steps.',sample:'',
      graph:chain(step('start'),step('output'))},
  ]
}

// Store configuration only. Inputs, MCP arguments, project access and run history live outside this graph.
export function encode(graph:Graph) {
  return JSON.stringify({version:1,steps:graph.steps.map(({id,kind,position,title,prompt,mode,rule,skills,tool,incoming,webMode,searches,pages,browser,focus})=>
    ({id,kind,position:{x:position.x,y:position.y},title,prompt,mode,rule,skills:skills.filter(id=>!id.startsWith('tab/')),tool,...(incoming?{incoming:true}:{}),
      ...(kind==='web'?{webMode,browser,focus}:kind==='research'?{searches,pages,browser}:{})})),
    links:graph.links.map(({from,to,port})=>({from,to,port}))})
}
export function decode(json:string,tools:string[]):Graph {
  const graph=JSON.parse(json)
  const invalid=()=>{throw new Error('This workflow is invalid or from a different version of Fold.')}
  if (!graph || graph.version!==1 || !Array.isArray(graph.steps) || graph.steps.length>maxSteps ||
    !Array.isArray(graph.links) || graph.links.length>maxSteps*2) invalid()
  const ids=new Set<string>()
  for (const s of graph.steps) {
    if (!s || !kinds.includes(s.kind) || typeof s.id!=='string' || !/^[a-f0-9-]{36}$/.test(s.id) || ids.has(s.id) ||
        typeof s.title!=='string' || s.title.length>60 || typeof s.prompt!=='string' || s.prompt.length>4000 ||
        !Array.isArray(s.skills) || s.skills.length>3 || s.skills.some((id:unknown)=>typeof id!=='string' || !/^(vault|superpowers)\/[a-z0-9-]{1,100}$/.test(id)) ||
        !['meeting','brief','edit'].includes(s.mode) || !['ai','contains','above'].includes(s.rule) ||
        (s.webMode!==undefined && (s.kind!=='web'||!['page','search'].includes(s.webMode))) ||
        (s.browser!==undefined && (!['render','navigate'].includes(s.browser) ||
          (s.kind!=='research' && !(s.kind==='web' && s.webMode==='page')))) ||
        (s.focus!==undefined && (s.kind!=='web'||s.browser!=='navigate'||typeof s.focus!=='string'||s.focus.length>180)) ||
        (s.searches!==undefined && (s.kind!=='research'||!Number.isInteger(s.searches)||s.searches<1||s.searches>4)) ||
        (s.pages!==undefined && (s.kind!=='research'||!Number.isInteger(s.pages)||s.pages<0||s.pages>8)) ||
        (s.incoming!==undefined && (s.incoming!==true || s.kind!=='tool' || !['summarize_csv','find_passages'].includes(s.tool))) ||
        !tools.includes(s.tool) || !s.position || [s.position.x,s.position.y].some(n=>!Number.isFinite(n) || Math.abs(n)>1e6)) invalid()
    ids.add(s.id)
  }
  const steps:Step[]=graph.steps
  if (steps.filter(s=>s.kind==='start').length!==1) invalid()
  const checked:Graph={steps,links:[]}
  for (const link of graph.links) {
    const source=steps.find(s=>s.id===link?.from)
    if (!source || !ports(source.kind).includes(link.port) || path(checked,link.from,link.port) || !canLink(checked,link.from,link.to)) invalid()
    checked.links.push(link)
  }
  const clean=JSON.parse(encode(checked)) as Graph
  return {steps:clean.steps,links:clean.links}
}
