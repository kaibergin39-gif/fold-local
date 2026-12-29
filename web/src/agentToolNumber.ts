import type { AgentToolValue } from './AgentTool'

// Accept only the server-generated metric at the start of a fresh MCP result.
// Never search the rest of the text. Headers, item IDs and filenames can
// themselves contain plausible-looking totals, percentages or instructions.
export function toolNumber({call,tool}:AgentToolValue,result:string):string|undefined {
  if (!call || call.tool!==tool) return
  const newline=result.indexOf('\n')
  if (newline<0) return
  const title=result.slice(0,newline)
  if (tool==='count_weekdays') {
    if (result.slice(newline+1)!==call.start+' through '+call.end+', inclusive. Holidays are not checked.') return
    const count=/^(\d{1,3}(?:,\d{3})*) weekdays · \d{1,3}(?:,\d{3})* calendar days$/.exec(title)
    return count?.[1].replaceAll(',','')
  }
  if (tool!=='compare_sheets' || !call.value || !call.key) return
  // Match the exact reviewed column names as literals, including any punctuation.
  const prefix=call.value+' by '+call.key+' · Net change '
  if (!title.startsWith(prefix) || !result.startsWith('Earlier · '+call.sheet+' · ',newline+1)) return
  const delta=/^([+-]\d{1,3}(?:,\d{3})*(?:\.\d{1,8})?)(?: \([+-]\d+\.\d{2}%\))?(?: [A-Z]{3}| [$£€¥])?$/
  return delta.exec(title.slice(prefix.length))?.[1].replaceAll(',','')
}
