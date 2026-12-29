import { useEffect, useState } from 'react'
import { tools } from './connectorCatalog'
import { ArrowRightIcon } from '@phosphor-icons/react'
import { readDocument, type Attachment } from './client'
import { readSheet, scanPage, today, type Call, type Preview, type Sheet, type Start, type Tool } from './connectorApi'

export type Perform = (label:string, action:(signal:AbortSignal)=>Promise<void>)=>Promise<void>
type Props = {initial?:Start; tool:Tool; perform:Perform; busy:boolean; close:()=>void; review:(call:Call)=>void}
type Selection = {file:File; data:Sheet}
const documentTypes = '.txt,.md,.csv,.pdf,.docx'
const localZone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
const zones = Array.from(new Set([localZone,'UTC',...Intl.supportedValuesOf('timeZone')]))

function DocumentField({file,change,title,accept,perform}:{
  file?:Attachment;change:(file?:Attachment)=>void;title:string;accept:string;perform:Perform
}) {
  return file ? <div className="connectorFile"><b>{title}</b>
    <div><span className="truncate" title={file.name}>{file.name}</span>
      <button aria-label={'Remove '+title} onClick={()=>change()}>Remove</button></div>
  </div> : <label>{title}
    <input type="file" accept={accept} onChange={e=>{
      const picked=e.target.files?.[0]
      e.target.value=''
      if (picked) void perform('Reading the selected file locally…',async signal=>{
        const document=await readInput(picked,accept)
        if (!signal.aborted) change(document)
      })
    }}/>
  </label>
}

async function readInput(file:File, accept:string):Promise<Attachment> {
  if (accept!=='.eml' && accept!=='.ics') return readDocument(file)
  if (!file.name.toLowerCase().endsWith(accept) || file.size>96000)
    throw new Error('Choose a small '+accept+' file with up to 24,000 characters.')
  let text:string
  try { text = new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer()) }
  catch { throw new Error('Save the file as UTF-8 before importing it.') }
  if (!text.trim() || text.length>24000) throw new Error('Choose a text export with 1 to 24,000 characters.')
  return {name:file.name,text}
}

function SheetField({selection,change,title,load}:{
  selection?:Selection;change:()=>void;title:string;load:(file:File,sheet?:string)=>void
}) {
  if (!selection) return <label>{title}<input type="file" accept=".xlsx,.csv" onChange={e=>{
    const f=e.target.files?.[0]
    e.target.value=''
    if (f) load(f)
  }}/></label>
  const {file,data}=selection
  return <div className="connectorFile"><b>{title}</b>
    <div><span className="truncate" title={file.name}>{file.name}</span>
      <button aria-label={'Remove '+title} onClick={change}>Remove</button></div>
    <select aria-label={title+' sheet'} value={data.sheet} onChange={e=>load(file,e.target.value)}>
      {data.sheets.map(name=><option key={name}>{name}</option>)}
    </select>
    {data.text && <small>{data.rows} rows · {data.headers.length} columns</small>}
    {data.warnings.map((w,i)=><small className="attention" key={i}>{w}</small>)}
  </div>
}

function zoneField(title:string, value:string, set:(zone:string)=>void) {
  return <label>{title}<input value={value} list="foldTimeZones" autoComplete="off" maxLength={70} spellCheck={false}
    onChange={e=>set(e.target.value)}/></label>
}

function columnHint(cols:string[],hint?:string) {
  return cols.find(c=>c.toLowerCase()===hint?.toLowerCase()) || ''
}

// Keep incomplete fields in memory so the node editor can switch inspectors
// without forgetting a file selection or an unverified OCR correction.
export type ConnectorFields = {
  start:string;end:string;days:string;source:string;target:string;phrase:string
  first?:Attachment;second?:Attachment;files:Attachment[];a?:Selection;b?:Selection
  key:string;value:string;scan?:File;page:string;preview?:Preview;verified:boolean
}

export function initialFields(initial?:Start):ConnectorFields {
  const plan=initial?.plan
  return {
    start:plan?.start || today(), end:plan?.end || '', days:plan ? String(plan.days ?? '') : '1',
    source:plan?.source_zone || localZone,
    target:plan?.target_zone || (localZone==='America/New_York'?'Europe/London':'America/New_York'),
    phrase:plan?.phrase || '', first:initial?.attachment, files:[], key:'', value:'',
    scan:initial?.file, page:'1', verified:false,
  }
}

function options(tool:Tool, fields:ConnectorFields, plan?:Start['plan']) {
  const {a,b,key,value}=fields
  const sheets=tools[tool].server==='Spreadsheets'
  const compare=tool==='compare_sheets'
  const diff=tool==='compare_documents'
  const calendar=tool==='calendar_gaps'
  const mail=tool==='mail_summary'
  const search=tool==='find_project_passages'
  const zonesNeeded=calendar || tool==='overlap_hours'
  const format=mail?'.eml':calendar?'.ics':tool==='summarize_csv'?'.csv':documentTypes
  const common=(a?.data.headers || []).filter(h=>!compare || !!b?.data.headers.includes(h))
  const selectedKey=key || columnHint(common,plan?.key)
  const selectedValue=value || columnHint(common,plan?.value)
  return {sheets,compare,diff,calendar,mail,search,zonesNeeded,format,common,selectedKey,selectedValue}
}

export function connectorCall(tool:Tool, fields:ConnectorFields, plan?:Start['plan']):Call | undefined {
  const {start,end,days,source,target,phrase,first,second,files,a,b,scan,preview,verified}=fields
  const {sheets,compare,diff,calendar,search,common,selectedKey,selectedValue}=options(tool,fields,plan)
  if (sheets) {
    if (!a?.data.text || (compare && !b?.data.text)) return
    const {name,sheet,text}=a.data
    if (tool==='profile_sheet') return {tool,name,sheet,text}
    if (!common.includes(selectedKey) || !common.includes(selectedValue) || selectedValue===selectedKey) return
    const sheetCall={tool,name,sheet,text,key:selectedKey,value:selectedValue}
    if (compare && b) return {...sheetCall,other_name:b.data.name,other_sheet:b.data.sheet,other_text:b.data.text}
    return sheetCall
  }
  if (tool==='read_scan') {
    if (scan && preview?.text.trim() && verified) return {tool,name:scan.name,text:preview.text,page:preview.page}
    return
  }
  if (search) {
    if (files.length && phrase.trim()) return {tool,files,phrase:phrase.trim()}
    return
  }
  if (tools[tool].server==='Dates') {
    if (!start) return
    if (calendar) return first && source ? {tool,start,source_zone:source,...first} : undefined
    if (tool==='overlap_hours') return source && target ? {tool,start,source_zone:source,target_zone:target} : undefined
    if (tool==='count_weekdays') return end && end>=start ? {tool,start,end} : undefined
    if (days && Number.isInteger(+days) && Math.abs(+days)<=3650) return {tool,start,days:+days}
    return
  }
  if (!first) return
  if (diff) return second ? {tool,...first,other_name:second.name,other_text:second.text} : undefined
  if (tool==='find_passages') return phrase.trim() ? {tool,...first,phrase:phrase.trim()} : undefined
  return {tool,...first}
}

export function ConnectorInputs({initial,tool,perform,busy,close,review}:Props) {
  const [fields,setFields]=useState(()=>initialFields(initial))
  const call=connectorCall(tool,fields,initial?.plan)
  return <>
    <ConnectorForm initial={initial} tool={tool} perform={perform} busy={busy} fields={fields} onChange={setFields}/>
    <div className="confirm">
      <button className="outline" onClick={close}>Cancel</button>
      <button className="connectorPrimary" disabled={busy || !call} onClick={()=>call && review(call)}>Review inputs <ArrowRightIcon size={16}/></button>
    </div>
  </>
}

type FormProps = Omit<Props,'close'|'review'> & {fields:ConnectorFields;onChange:(next:ConnectorFields)=>void}

export function ConnectorForm({initial,tool,perform,busy,fields,onChange}:FormProps) {
  const {start,end,days,source,target,phrase,first,second,files,a,b,scan,page,preview,verified}=fields
  const {sheets,compare,diff,calendar,mail,search,zonesNeeded,format,common,selectedKey,selectedValue}=
    options(tool,fields,initial?.plan)
  const update=(patch:Partial<ConnectorFields>)=>onChange({...fields,...patch})

  function loadSheet(isFirst:boolean,file:File,sheet?:string) {
    void perform('Reading the selected sheet locally…',async signal=>{
      const data=await readSheet(file,signal,sheet)
      if (!signal.aborted) update({key:'',value:'',[isFirst?'a':'b']:{file,data}})
    })
  }
  useEffect(()=>{
    const file=initial?.file
    if (!file || tool==='read_scan') return
    if (sheets) loadSheet(true,file)
    else void perform('Reading the selected file locally…',async signal=>{
      const first=await readInput(file,format)
      if (!signal.aborted) update({first})
    })
  },[])

  return <>
    <fieldset disabled={busy}>
      {sheets ? <>
        <SheetField selection={a} change={()=>update({a:undefined})} title={compare?'Original workbook':'Workbook or CSV'} load={(f,s)=>loadSheet(true,f,s)}/>
        {compare && <SheetField selection={b} change={()=>update({b:undefined})} title="Revised workbook" load={(f,s)=>loadSheet(false,f,s)}/>}
        {tool!=='profile_sheet' && !!a?.data.text && (!compare || !!b?.data.text) && <>
          <label>{compare?'Match rows by':'Group by'}<select value={selectedKey} onChange={e=>update({key:e.target.value})}>
            <option value="">Choose a column</option>{common.map(c=><option key={c}>{c}</option>)}
          </select></label>
          <label>Amount column<select value={selectedValue} onChange={e=>update({value:e.target.value})}>
            <option value="">Choose a column</option>{common.map(c=><option key={c} disabled={c===selectedKey}>{c}</option>)}
          </select></label>
          {common.length<2 && <small className="full">Choose sheets with at least two matching headers.</small>}
        </>}
      </> : tool==='read_scan' ? <>
        <label>Scan or photo<input type="file" accept=".pdf,.jpg,.jpeg,.png" onChange={e=>{
          update({preview:undefined,verified:false,scan:e.target.files?.[0],page:'1'})
        }}/>{scan && <small>{scan.name}</small>}</label>
        {scan && /\.pdf$/i.test(scan.name) && <label>PDF page<input type="number" min="1" max="10000" value={page}
          onChange={e=>update({page:e.target.value,preview:undefined,verified:false})}/></label>}
        {scan && <button className="outline scanButton" disabled={!Number.isInteger(+page) || +page<1 || +page>10000}
          onClick={()=>void perform('Reading page '+page+' with Apple Vision…',async signal=>{
            update({preview:undefined,verified:false})
            const next=await scanPage(scan,+page,signal)
            if (!signal.aborted) update({preview:next,verified:false})
          })}>Read page locally</button>}
        {preview && <div className="full">
          <small>Page {preview.page} of {preview.pages} · {preview.uncertain.length ?
            'Double-check original lines '+preview.uncertain.join(', ')+'.' : 'Review each number against the original.'}</small>
          <textarea aria-label="Recognised text" value={preview.text} maxLength={24000} rows={7} spellCheck={false}
            onChange={e=>update({preview:{...preview,text:e.target.value},verified:false})}/>
          <label className="connectorRemember"><input type="checkbox" checked={verified} onChange={e=>update({verified:e.target.checked})}/>I checked the extracted text and numbers</label>
        </div>}
      </> : <>
        {tools[tool].server==='Dates' && <>
          <label>Start date<input type="date" value={start} onChange={e=>update({start:e.target.value})}/></label>
          {tool==='shift_deadline' && <label>Weekdays to move<input type="number" min="-3650" max="3650" value={days}
            onChange={e=>update({days:e.target.value})}/></label>}
          {tool==='count_weekdays' && <label>End date<input type="date" min={start} value={end} onChange={e=>update({end:e.target.value})}/></label>}
          {zonesNeeded && <>
            <datalist id="foldTimeZones">{zones.map(z=><option key={z}>{z}</option>)}</datalist>
            {zoneField('Time zone',source,source=>update({source}))}
            {!calendar && zoneField('Compare with',target,target=>update({target}))}
          </>}
        </>}
        {(calendar || (tools[tool].server==='Documents' && !search)) && <>
          <DocumentField title={diff?'Original document':calendar?'Calendar export':mail?'Saved email':'Choose a document'}
            file={first} change={first=>update({first})} perform={perform} accept={format}/>
          {diff && <DocumentField title="Revised document" file={second} change={second=>update({second})} perform={perform} accept={format}/>}
        </>}
        {search && <label>Choose 2–6 documents<input type="file" multiple accept={documentTypes} onChange={e=>{
          const chosen=Array.from(e.target.files || [])
          e.target.value=''
          update({files:[]})
          void perform('Reading the selected documents…',async signal=>{
            if (chosen.length<2 || chosen.length>6) throw new Error('Select between two and six documents.')
            const docs:Attachment[]=[]
            for (const f of chosen){
              if (signal.aborted) return
              docs.push(await readDocument(f))
            }
            if (docs.reduce((n,d)=>n+d.text.length,0)>48000) throw new Error('Select files with up to 48,000 characters in total.')
            if (!signal.aborted) update({files:docs})
          })
        }}/>{files.map((f,i)=><small key={i}>{f.name}</small>)}</label>}
        {(search || tool==='find_passages') && <label>Search phrase<input value={phrase} maxLength={128}
          autoComplete="off" spellCheck={false} onChange={e=>update({phrase:e.target.value})}/></label>}
      </>}
    </fieldset>
    <small>{sheets?'XLSX or CSV · Up to 5 MiB and 2,000 rows per sheet. Only the selected sheet text goes to the tool.':
      tool==='read_scan'?'JPEG, PNG or PDF up to 5 MiB. Apple Vision reads one page locally. Only the text you confirm goes to the tool.':
      calendar?'One .ics snapshot, up to 24,000 characters. No live calendar access.':
      mail?'Select a UTF-8 .eml with up to 24,000 characters. The full message is included in the review.':
      zonesNeeded?'Shared hours use 09:00 to 17:00 in both time zones. No calendar access.':
      tool==='summarize_csv'?'Comma-separated CSV up to 5 MiB and 24,000 characters.':
      tools[tool].server==='Documents'?'TXT, MD, PDF with text, DOCX or CSV · 5 MiB and 24,000 characters per file.':
      tool==='count_weekdays' && end && end<start?'End date must be on or after the start date.':
      'Monday to Friday. Holidays are not checked.'+(tool==='shift_deadline'?' Use a negative number to move back.':'')}</small>
  </>
}
