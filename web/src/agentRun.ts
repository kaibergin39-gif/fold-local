import { applyPacket, reply, type Budget, type Turn } from './client'
import { type ChatScope, hasSession } from './projectApi'
import { stream } from './Workflows'
import { runAgentTool, toolProblem, toolNumber, type AgentToolValue } from './AgentTool'
import { type Graph, type Port, type Step, firstStep, path, validate, maxSteps } from './agentGraph'
import type { Skill } from './skillApi'
import { onlineIssue, onlineRequest, onlineResult, type WebReference } from './agentOnline'

export type Inputs = {
  source:string; tools:Record<string,AgentToolValue>; skills:Skill[]; project?:ChatScope
}
export type Trace = {id:string;status:'running'|'done'|'error'; message:string; output?:string; evidence?:string; via?:Port; sources?:WebReference[]; usage?:Budget}
export type Pause = {kind:'choice'|'review'|'tool'|'online'; title:string; text:string; detail:string}
type Callbacks = {
  update:(entry:Trace)=>void
  pause:(request:Pause)=>Promise<string>
}
const number=/^[+-]?(?:\d+(?:\.\d+)?|\.\d+)$/
const numeric=(s:string)=>s.trim().length<=100 && number.test(s.trim())
function greater(a:string,b:string) {
  const scale=(value:string)=>{
    const [whole,fraction='']=value.trim().split('.')
    return BigInt(whole+fraction.padEnd(100,'0'))
  }
  return scale(a)>scale(b)
}

export function preflight(graph:Graph,inputs:Inputs) {
  const problem=validate(graph)
  if (problem) return problem
  for (const s of graph.steps) {
    const fail=(error:string)=>({id:s.id,error})
    if (!s.title.trim()) return fail('Name this node before running.')
    if (s.kind==='start' && !inputs.source.trim()) {
      const first=firstStep(graph)
      if (!first || (first.kind!=='web' && first.kind!=='research' && !(first.kind==='tool' && !first.incoming)))
        return fail('Add text or attach a document at the input node.')
    }
    if (s.kind==='web' || s.kind==='research') {
      const detail=onlineIssue(s)
      if (detail) return fail(detail)
    }
    if (s.kind==='project' && (!inputs.project || !hasSession())) return fail('Unlock the vault and choose a project for this run.')
    if (s.kind==='project' || s.kind==='write') {
      if (!s.prompt.trim()) return fail('Give “'+s.title+'” instructions.')
      if (s.skills.some(id=>!inputs.skills.some(skill=>skill.id===id))) return fail('A selected skill is unavailable. Reattach or remove it.')
    }
    if (s.kind==='tool') {
      const value=inputs.tools[s.id]
      if (!value || value.tool!==s.tool) return fail('Choose the inputs for this local tool.')
      if (s.incoming && s.tool==='find_passages' && !value.fields?.phrase.trim()) return fail('Enter a search phrase.')
      const issue=!s.incoming && toolProblem(value)
      if (issue) return fail(issue)
    }
    if (s.kind==='decision') {
      if (!s.prompt.trim() || s.prompt.length>1000) return fail('Enter a decision rule of 1–1,000 characters.')
      if (s.rule==='above' && !numeric(s.prompt)) return fail('Use a numeric threshold with a decimal point and no units.')
    }
  }
}

async function branch(s:Step,text:string,signal:AbortSignal,pause:Callbacks['pause'],metric?:string) {
  const rule=s.prompt.trim()
  const choose=(match:boolean,reason:string)=>({via:match?'yes' as const:'no' as const,message:reason,evidence:''})
  if (s.rule==='contains') {
    const found=text.toLowerCase().includes(rule.toLowerCase())
    return choose(found,(found?'Found “':'Did not find “')+rule+'”.')
  }
  let detail='The input must be a single number. Check it and choose a path.'
  const value=metric??text
  if (s.rule==='above' && numeric(value)) {
    const over=greater(value,rule)
    return choose(over,value.trim()+(over?' > ':' ≤ ')+rule)
  }
  if (s.rule==='ai') {
    if (text.length>20000) throw new Error('Shorten the decision input to 20,000 characters or fewer.')
    const response=await fetch('/api/agent/decide',{method:'POST',signal,headers:{'x-fold':'1','content-type':'application/json'},
      body:JSON.stringify({question:rule,text})})
    const data=await response.json()
    if (!response.ok) throw new Error(data.detail || 'The decision could not be completed.')
    if ((data.decision==='yes'||data.decision==='no') && data.quote?.trim() && text.includes(data.quote))
      return {via:data.decision as 'yes'|'no',message:String(data.reason),evidence:String(data.quote)}
    detail=data.reason || 'Check the input before choosing a path.'
  }
  const answer=await pause({kind:'choice',title:s.rule==='above'?'Above '+rule+'?':rule,text,detail})
  if (answer!=='yes' && answer!=='no') throw new Error('No path chosen.')
  return {via:answer as 'yes'|'no',message:'Path chosen by you.',evidence:''}
}

export async function execute(graph:Graph,inputs:Inputs,signal:AbortSignal,{update,pause}:Callbacks) {
  const issue=preflight(graph,inputs)
  if (issue) throw new Error(issue.error)
  const visited=new Set<string>()
  let current=graph.steps.find(s=>s.kind==='start')
  let text=''
  let metric:string|undefined
  while (current) {
    signal.throwIfAborted()
    const s:Step=current
    if (visited.has(s.id) || visited.size>=maxSteps) throw new Error('Workflow stopped at the step limit.')
    visited.add(s.id)
    const progress=(message:string)=>update({id:s.id,status:'running',message})
    progress('Running locally…')
    let via:Port='next',message='Completed',evidence=''
    let sources:WebReference[]|undefined
    let usage:Budget|undefined
    const previousMetric=metric
    metric=undefined
    switch (s.kind) {
      case 'start':
        text=inputs.source.trim()
        message=text?text.length.toLocaleString()+' characters':'No starting text'
        break
      case 'web':
      case 'research': {
        const {request,review}=onlineRequest(s)
        const choice=await pause(review)
        signal.throwIfAborted()
        if (choice!=='allow') throw new Error('Public request declined.')
        progress('Starting approved lookup…')
        let turn=request
        for await (const packet of reply([turn],false,signal,false)) {
          signal.throwIfAborted()
          turn=applyPacket(turn,packet)
          if (packet.progress) progress([packet.progress.label,packet.progress.detail].filter(Boolean).join(' · '))
        }
        const result=onlineResult(turn)
        text=[text,result.output].filter(Boolean).join('\n\n')
        if (text.length>150000) throw new Error('This result exceeds 150,000 characters. Reduce the input or browsing budget.')
        sources=result.sources
        usage=turn.usage || (turn.web ? turn.web.kind==='page'?{searches:0,pages:1}:{searches:1,pages:0} : undefined)
        message=result.message
        break
      }
      case 'decision': {
        progress('Checking the evidence…')
        const outcome=await branch(s,text,signal,pause,previousMetric)
        via=outcome.via
        message=(via==='yes'?'Yes':'No')+' · '+outcome.message
        evidence=outcome.evidence
        break
      }
      case 'review':
        text=await pause({kind:'review',title:s.title,text,detail:s.prompt||'Review or edit the text before it goes to the next step.'})
        if (!text.trim()) throw new Error('The review was empty.')
        message='Reviewed by you'
        break
      case 'tool': {
        const value=inputs.tools[s.id]
        let tool=value
        if (s.incoming) {
          if (!text.trim() || text.length>24000) throw new Error('Use 1–24,000 characters for this tool.')
          const call:AgentToolValue['call']=s.tool==='find_passages'
            ? {tool:s.tool,name:'Previous step.txt',text,phrase:value.fields!.phrase.trim()}
            : {tool:s.tool,name:'Previous step.csv',text}
          tool={...value,call}
        }
        const result=await runAgentTool(tool,signal,async preview=>{
          await pause({kind:'tool',title:s.title,text:preview,detail:'Only the inputs below go to this local tool.'})
          progress('Running local tool…')
        })
        metric=toolNumber(tool,result)
        text=s.incoming?result:[text,result].filter(Boolean).join('\n\n')
        message='Approved once · Read only'
        break
      }
      case 'specialist': {
        let result=''
        if (text.length>24000) throw new Error('Shorten the specialist input to 24,000 characters or fewer.')
        await stream('run',{kind:s.mode,text},signal,part=>{
          if (part.progress) progress(part.progress.label)
          if (part.text && part.draft) result=part.text
        },false)
        if (!result) throw new Error('No draft passed the specialist checks.')
        text=result
        message='Specialist checks passed'
        break
      }
      case 'project':
      case 'write': {
        if (text.length>24000) throw new Error('Shorten the incoming material to 24,000 characters or fewer.')
        let turn:Turn={id:s.id,mode:'chat',agentStep:true,prompt:s.prompt,answer:'',detail:'balanced',
          file:text?{name:'Previous step.txt',text}:undefined,
          project:s.kind==='project'?inputs.project:undefined,
          skills:s.skills.map(id=>inputs.skills.find(item=>item.id===id)!)}
        for await (const packet of reply([turn],false,signal,false)) {
          signal.throwIfAborted()
          if (packet.webProposal || packet.proposal) throw new Error('This step requested another action. Use local writing instructions only.')
          turn=applyPacket(turn,packet)
          if (packet.progress) progress(packet.progress.label)
        }
        if (!turn.answer.trim()) throw new Error('No answer came back from the local model.')
        if (s.kind==='project') {
          const hits=turn.projectContext?.matches
          if (!hits?.length) throw new Error('No matching project passages. Refine the project question or add relevant sources.')
          evidence=hits.map((m,i)=>'['+(i+1)+'] '+m.name+' · '+m.section+'\n'+m.excerpt).join('\n\n')
          message=hits.length+' project references'
        }
        text=turn.answer
        break
      }
      case 'output':
        if (!text.trim()) throw new Error('The output was empty.')
        message='Ready for review'
    }
    signal.throwIfAborted()
    update({id:s.id,status:'done',message,via,evidence,output:text,sources,usage})
    if (s.kind==='output') return text
    const target=path(graph,s.id,via)
    current=graph.steps.find(n=>n.id===target)
  }
  throw new Error('This path does not reach an output.')
}
