import type { Attachment } from './client'
import { tools, type Tool } from './connectorCatalog'
import { logged, type Usage } from './activityLog'
export type { Tool }

export type Draft = {tool:Tool;start?:string;end?:string;days?:number;phrase?:string;key?:string;value?:string;
  source_zone?:string;target_zone?:string}
export type Start = {goal:string; plan?:Draft; file?:File; attachment?:Attachment; fromSend?:boolean}
export type Call = {tool:Tool;[key:string]:string | number | Attachment[]}
export type Sheet = Attachment & {sheet:string; sheets:string[]; headers:string[]; rows:number; warnings:string[]}
export type Preview = {text:string; page:number; pages:number; uncertain:number[]}

let tabId = ''
export function tab() {
  if (!tabId) tabId = crypto.randomUUID().replaceAll('-', '')
  return tabId
}
async function responseData<T>(response:Response):Promise<T> {
  const value = await response.json().catch(() => undefined)
  if (!response.ok || value===undefined) throw new Error(value?.detail || 'Check that Fold is running.')
  return value
}
function usage(path:string,data:object):Usage|undefined {
  const {call,decision}=data as {call?:Call;decision?:string}
  const approval=decision==='deny'||decision==='remember'||decision==='granted'?decision:'once'
  switch(path) {
    case 'run': return call && Object.hasOwn(tools,call.tool)?{action:'mcp',tools:[call.tool],approval}:undefined
    case 'scan': return {action:'scan',attachment:true}
    case 'github/run': return {action:'github',approval}
    case 'research/crossref': return {action:'crossref',approval}
    case 'research/zotero': return {action:'zotero'}
    case 'mac/run': return {action:'mac',intent:'import',approval}
    default: return
  }
}
export async function request<T>(path:string, data:object, signal?:AbortSignal, log=true):Promise<T> {
  return logged(log?usage(path,data):undefined,()=>call<T>(path,data,signal),signal)
}
async function call<T>(path:string,data:object,signal?:AbortSignal):Promise<T> {
  return responseData(await fetch('/api/connectors/' + path, {
    method:'POST', headers:{'content-type':'application/json','x-fold':'1'}, signal,
    body:JSON.stringify(data),
  }))
}
export function clearConnectors() {
  if (tabId) {
    void request('reset', {tab:tabId}).catch(() => {})
    tabId = ''
  }
}
export function today() {
  const now = new Date()
  return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0,10)
}
export async function readSheet(file:File, signal:AbortSignal, sheet?:string):Promise<Sheet> {
  if (file.size>5242880) throw new Error('Choose a spreadsheet up to 5 MiB.')
  return responseData(await fetch('/api/connectors/sheets',{
    method:'POST',body:file,signal,headers:{'x-fold':'1','x-filename':encodeURIComponent(file.name),
      ...(sheet ? {'x-sheet':encodeURIComponent(sheet)} : {})},
  }))
}
export async function scanPage(file:File, page:number, signal:AbortSignal):Promise<Preview> {
  if (file.size>5242880) throw new Error('Choose a scan up to 5 MiB.')
  const base64 = await new Promise<string>((resolve,reject)=>{
    const reader=new FileReader()
    reader.onerror = ()=>reject(new Error('This file cannot be read.'))
    reader.onload = ()=>resolve(String(reader.result).split(',')[1])
    reader.readAsDataURL(file)
  })
  return request('scan',{name:file.name,base64,page},signal)
}

// Inspect only a submitted short local prompt. Suggestions have no tool access.
export async function planLocal(goal:string, file?:File, attachment?:Attachment) {
  let plan:Draft|null=null
  if (goal && goal.length<=600) {
    plan=await request<Draft|null>('draft',{text:goal,automatic:true,today:today()},AbortSignal.timeout(3000))
  }
  if (file) {
    if (/\.xlsx$/i.test(file.name)) plan=plan && ['profile_sheet','group_sheet','compare_sheets'].includes(plan.tool)?plan:{tool:'profile_sheet'}
    else if (/\.eml$/i.test(file.name)) plan={tool:'mail_summary'}
    else if (/\.ics$/i.test(file.name)) plan=plan?.tool==='calendar_gaps'?plan:{tool:'calendar_gaps'}
    else plan={tool:'read_scan'}
  }
  return {goal,plan:plan || undefined,file,attachment}
}

export function selectionFor(start:Start|undefined, tool:Tool, goal:string, plan?:Draft):Start {
  const attachment=start?.attachment
  const file=start?.file
  if (['profile_sheet','group_sheet','compare_sheets'].includes(tool)) {
    const workbook=file && /\.xlsx$/i.test(file.name) ? file :
      attachment && /\.csv$/i.test(attachment.name) ? new File([attachment.text],attachment.name,{type:'text/csv'}) : undefined
    return {goal,plan,file:workbook}
  }
  if (file && ((tool==='read_scan' && /\.(png|jpe?g|pdf)$/i.test(file.name)) ||
      (tool==='mail_summary' && /\.eml$/i.test(file.name)) ||
      (tool==='calendar_gaps' && /\.ics$/i.test(file.name)))) return {goal,plan,file}
  if (['find_passages','compare_documents'].includes(tool) ||
      (tool==='summarize_csv' && attachment && /\.csv$/i.test(attachment.name))) return {goal,plan,attachment}
  return {goal,plan}
}

export function localCandidate(value:string) {
  return value.length<=600 && !value.includes('\n') &&
    /\b(weekdays?|workdays?|business days?|working days?|deadline|xlsx|excel|sheets?|worksheets?|spreadsheets?|csvs?|workbooks?|documents?|contracts?|agreements?|files?|pdfs?|docx|drafts?|passages?|scan(?:ned)?|receipt|ocr|eml|ics|calendar|overlaps?|meeting|working hours)\b/i.test(value)
}
