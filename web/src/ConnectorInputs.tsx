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
      if (picked) void perform('Reading the selected file locally…',async ()=>change(await readInput(picked,accept)))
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

export function ConnectorInputs({initial,tool,perform,busy,close,review}:Props) {
  const plan=initial?.plan
  const [start,setStart]=useState(plan?.start || today())
  const [end,setEnd]=useState(plan?.end || '')
  const [days,setDays]=useState(plan ? String(plan.days ?? '') : '1')
  const [source,setSource]=useState(plan?.source_zone || localZone)
  const [target,setTarget]=useState(plan?.target_zone || (localZone==='America/New_York'?'Europe/London':'America/New_York'))
  const [phrase,setPhrase]=useState(plan?.phrase || '')
  const [first,setFirst]=useState(initial?.attachment)
  const [second,setSecond]=useState<Attachment>()
  const [files,setFiles]=useState<Attachment[]>([])
  const [a,setA]=useState<Selection>()
  const [b,setB]=useState<Selection>()
  const [key,setKey]=useState('')
  const [value,setValue]=useState('')
  const [scan,setScan]=useState(initial?.file)
  const [page,setPage]=useState('1')
  const [preview,setPreview]=useState<Preview>()
  const [verified,setVerified]=useState(false)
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

  function loadSheet(isFirst:boolean,file:File,sheet?:string) {
    void perform('Reading the selected sheet locally…',async signal=>{
      const data=await readSheet(file,signal,sheet)
      if (!signal.aborted) {
        setKey('');setValue('')
        const update=isFirst?setA:setB
        update({file,data})
      }
    })
  }
  useEffect(()=>{
    const file=initial?.file
    if (!file || tool==='read_scan') return
    if (sheets) loadSheet(true,file)
    else void perform('Reading the selected file locally…',async ()=>setFirst(await readInput(file,format)))
  },[])

  function makeCall():Call | undefined {
    if (sheets) {
      if (!a?.data.text || (compare && !b?.data.text)) return
      const {name,sheet,text}=a.data
      if (tool==='profile_sheet') return {tool,name,sheet,text}
      if (!common.includes(selectedKey) || !common.includes(selectedValue) || selectedValue===selectedKey) return
      const fields={tool,name,sheet,text,key:selectedKey,value:selectedValue}
      if (compare && b) return {...fields,other_name:b.data.name,other_sheet:b.data.sheet,other_text:b.data.text}
      return fields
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
  const call=makeCall()
  return <>
    <fieldset disabled={busy}>
      {sheets ? <>
        <SheetField selection={a} change={()=>setA(undefined)} title={compare?'Original workbook':'Workbook or CSV'} load={(f,s)=>loadSheet(true,f,s)}/>
        {compare && <SheetField selection={b} change={()=>setB(undefined)} title="Revised workbook" load={(f,s)=>loadSheet(false,f,s)}/>}
        {tool!=='profile_sheet' && !!a?.data.text && (!compare || !!b?.data.text) && <>
          <label>{compare?'Match rows by':'Group by'}<select value={selectedKey} onChange={e=>setKey(e.target.value)}>
            <option value="">Choose a column</option>{common.map(c=><option key={c}>{c}</option>)}
          </select></label>
          <label>Amount column<select value={selectedValue} onChange={e=>setValue(e.target.value)}>
            <option value="">Choose a column</option>{common.map(c=><option key={c} disabled={c===selectedKey}>{c}</option>)}
          </select></label>
          {common.length<2 && <small className="full">Choose sheets with at least two matching headers.</small>}
        </>}
      </> : tool==='read_scan' ? <>
        <label>Scan or photo<input type="file" accept=".pdf,.jpg,.jpeg,.png" onChange={e=>{
          setPreview(undefined);setVerified(false);setScan(e.target.files?.[0]);setPage('1')
        }}/>{scan && <small>{scan.name}</small>}</label>
        {scan && /\.pdf$/i.test(scan.name) && <label>PDF page<input type="number" min="1" max="10000" value={page}
          onChange={e=>{setPage(e.target.value);setPreview(undefined);setVerified(false)}}/></label>}
        {scan && <button className="outline scanButton" disabled={!Number.isInteger(+page) || +page<1 || +page>10000}
          onClick={()=>void perform('Reading page '+page+' with Apple Vision…',async signal=>{
            setPreview(undefined);setVerified(false)
            setPreview(await scanPage(scan,+page,signal))
          })}>Read page locally</button>}
        {preview && <div className="full">
          <small>Page {preview.page} of {preview.pages} · {preview.uncertain.length ?
            'Double-check original lines '+preview.uncertain.join(', ')+'.' : 'Review each number against the original.'}</small>
          <textarea aria-label="Recognised text" value={preview.text} maxLength={24000} rows={7} spellCheck={false}
            onChange={e=>{setPreview({...preview,text:e.target.value});setVerified(false)}}/>
          <label className="connectorRemember"><input type="checkbox" checked={verified} onChange={e=>setVerified(e.target.checked)}/>I checked the extracted text and numbers</label>
        </div>}
      </> : <>
        {tools[tool].server==='Dates' && <>
          <label>Start date<input type="date" value={start} onChange={e=>setStart(e.target.value)}/></label>
          {tool==='shift_deadline' && <label>Weekdays to move<input type="number" min="-3650" max="3650" value={days}
            onChange={e=>setDays(e.target.value)}/></label>}
          {tool==='count_weekdays' && <label>End date<input type="date" min={start} value={end} onChange={e=>setEnd(e.target.value)}/></label>}
          {zonesNeeded && <>
            <datalist id="foldTimeZones">{zones.map(z=><option key={z}>{z}</option>)}</datalist>
            {zoneField('Time zone',source,setSource)}
            {!calendar && zoneField('Compare with',target,setTarget)}
          </>}
        </>}
        {(calendar || (tools[tool].server==='Documents' && !search)) && <>
          <DocumentField title={diff?'Original document':calendar?'Calendar export':mail?'Saved email':'Choose a document'}
            file={first} change={setFirst} perform={perform} accept={format}/>
          {diff && <DocumentField title="Revised document" file={second} change={setSecond} perform={perform} accept={format}/>}
        </>}
        {search && <label>Choose 2–6 documents<input type="file" multiple accept={documentTypes} onChange={e=>{
          const chosen=Array.from(e.target.files || [])
          e.target.value=''
          setFiles([])
          void perform('Reading the selected documents…',async signal=>{
            if (chosen.length<2 || chosen.length>6) throw new Error('Select between two and six documents.')
            const docs:Attachment[]=[]
            for (const f of chosen){
              if (signal.aborted) return
              docs.push(await readDocument(f))
            }
            if (docs.reduce((n,d)=>n+d.text.length,0)>48000) throw new Error('Select files with up to 48,000 characters in total.')
            setFiles(docs)
          })
        }}/>{files.map((f,i)=><small key={i}>{f.name}</small>)}</label>}
        {(search || tool==='find_passages') && <label>Search phrase<input value={phrase} maxLength={128}
          autoComplete="off" spellCheck={false} onChange={e=>setPhrase(e.target.value)}/></label>}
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
    <div className="confirm">
      <button className="outline" onClick={close}>Cancel</button>
      <button className="connectorPrimary" disabled={busy || !call} onClick={()=>call && review(call)}>Review inputs <ArrowRightIcon size={16}/></button>
    </div>
  </>
}
