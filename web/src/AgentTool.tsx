import { useEffect, useId, useRef, useState } from 'react'
import { type Call, request, tab, type Tool } from './connectorApi'
import { tools } from './connectorCatalog'
import { connectorCall, ConnectorForm, type ConnectorFields, initialFields, type Perform } from './ConnectorInputs'
import './agentTool.css'
export { toolNumber } from './agentToolNumber'

// Only the tool ID belongs in a saved flow. Fields can contain actual File
// objects and the complete text of selected documents.
export type AgentToolValue = {tool:Tool; fields?:ConnectorFields; call?:Call}

export function initialTool(tool:Tool):AgentToolValue {
  const fields=initialFields()
  return {tool,fields,call:connectorCall(tool,fields)}
}

export function toolProblem(value:AgentToolValue):string|undefined {
  const {tool,call}=value
  if (!Object.hasOwn(tools,tool)) return 'Choose a bundled local tool.'
  if (call?.tool===tool) return
  if (tool==='read_scan') return 'Read a page and check the extracted text and numbers.'
  if (tool==='count_weekdays') return 'Choose a start date and an end date on or after it.'
  return 'Complete the inputs for “'+tools[tool].title+'”.'
}

const labels:Record<string,string>={
  name:'File',other_name:'Revised file',text:'Contents',other_text:'Revised contents',
  sheet:'Sheet',other_sheet:'Revised sheet',key:'Key column',value:'Amount column',
  days:'Weekdays to move',start:'Start date',end:'End date',phrase:'Search phrase',
  source_zone:'Time zone',target_zone:'Compare with',page:'Page',
}

function preview(call:Call) {
  const selected=tools[call.tool]
  const lines=[selected.title+' · '+selected.server+' MCP', 'Local, read-only access for this step only.']
  for (const [key,value] of Object.entries(call)) {
    if (key==='tool') continue
    if (Array.isArray(value)) {
      for (const file of value) lines.push('File · '+file.name+'\n'+file.text)
    } else {
      const separator=key==='text' || key==='other_text' ? '\n' : ' · '
      lines.push((labels[key] || key)+separator+value)
    }
  }
  return lines.join('\n\n')
}

export async function runAgentTool(value:AgentToolValue,signal:AbortSignal,review:(text:string)=>Promise<void>):Promise<string> {
  const problem=toolProblem(value)
  if (problem || !value.call) throw new Error(problem)
  signal.throwIfAborted()
  // Keep the reviewed inputs identical to the one-shot request. Never inherit
  // a standing permission from chat, even if the server reports one.
  const call=structuredClone(value.call)
  const session=tab()
  const {ticket}=await request<{ticket:string}>('review',{tab:session,call},signal)
  signal.throwIfAborted()
  await review(preview(call))
  signal.throwIfAborted()
  const {result}=await request<{result:string}>('run',{tab:session,ticket,call,decision:'once'},signal,false)
  signal.throwIfAborted()
  if (!result) throw new Error('The local tool returned no result.')
  const names=Array.isArray(call.files) ? call.files.map(f=>f.name) :
    [call.name,call.sheet,call.other_name,call.other_sheet].filter(Boolean)
  return result+(names.length?'\n\nSource · '+names.join(' · '):'')
}

type Props = {
  value:AgentToolValue;onChange:(value:AgentToolValue)=>void
  incoming?:boolean;onSource?:(value:boolean)=>void;onBusy?:(value:boolean)=>void
}

export function AgentTool({value,onChange,incoming,onSource,onBusy}:Props) {
  const chooser=useId()
  const task=useRef<AbortController|null>(null)
  const [working,setWorking]=useState('')
  const [error,setError]=useState('')
  const {tool}=value
  useEffect(()=>()=>{task.current?.abort();onBusy?.(false)},[])
  const perform:Perform=async (label,action)=>{
    if (task.current) return
    const controller=new AbortController()
    task.current=controller
    setWorking(label);onBusy?.(true)
    setError('')
    try {
      await action(controller.signal)
    } catch (e) {
      if (!controller.signal.aborted) setError(e instanceof Error ? e.message : 'Check the selected input.')
    } finally {
      task.current=null
      setWorking('');if (!controller.signal.aborted) onBusy?.(false)
    }
  }

  return <div className="agentTool">
    <div>
      <label htmlFor={chooser}>Local MCP tool</label>
      <select id={chooser} value={tool} disabled={!!working} onChange={event=>{
        setError('')
        onChange(initialTool(event.target.value as Tool))
      }}>
        {['Dates','Documents','Spreadsheets'].map(server=><optgroup label={server} key={server}>
          {(Object.keys(tools) as Tool[]).filter(id=>tools[id].server===server).map(id=>
            <option key={id} value={id}>{tools[id].title}</option>)}
        </optgroup>)}
      </select>
    </div>
    {onSource && (tool==='find_passages'||tool==='summarize_csv') &&
      <label>Read from
        <select value={incoming?'previous':'file'} disabled={!!working} onChange={event=>onSource(event.target.value==='previous')}>
          <option value="file">Selected file</option><option value="previous">Previous node output</option>
        </select>
      </label>}
    {incoming ? tool==='find_passages' && <label>Search phrase<input value={value.fields?.phrase||''} maxLength={128}
      autoComplete="off" spellCheck={false} onChange={e=>onChange({tool,fields:{...(value.fields||initialFields()),phrase:e.target.value}})}/></label>
    : <ConnectorForm key={tool} tool={tool} fields={value.fields || initialFields()} busy={!!working} perform={perform}
      onChange={fields=>onChange({tool,fields,call:connectorCall(tool,fields)})}/>}
    {working && <small role="status">{working}</small>}
    {error && <small role="alert">{error}</small>}
  </div>
}
