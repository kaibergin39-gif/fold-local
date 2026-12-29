import type {BrowserMode, BrowserOptions, WebRequest} from './client'
import './browserOptions.css'

export function browserLabel(browser:BrowserMode) {
  return browser==='navigate' ? 'Agent Browser' : 'Playwright'
}

export function browserScope(browser:BrowserMode, research=false) {
  if (research) return browser==='navigate'
    ? 'Playwright renders results. Agent Browser may select up to two same-origin links per result. Each attempt uses one page read. Failed sessions count all reserved reads.'
    : 'Playwright can retry unreadable pages with JavaScript. Each attempt and retry uses a page read, even if it fails.'
  return browser==='navigate'
    ? 'Playwright renders this page. Agent Browser may select up to two relevant links on the same site. Up to three pages in total.'
    : 'Playwright renders this page with JavaScript. One page only.'
}

export const browserNetwork = 'Each page allows up to 24 extra same-origin requests for scripts, styles and data outside the page budget. Up to four redirects per request. No sign-in, form submissions or saved profile.'

export function navigationNote(read:number,attempts?:number) {
  if (!attempts) return ''
  if (attempts>read) return 'Used '+read+' of '+attempts+' attempted pages. Other links were unavailable or duplicates.'
  return read===1 ? 'Only the starting page was read. No matching same-site links were found.' : ''
}

export function focusProblem(focus='') {
  if (!focus.trim()) return 'Enter a public goal to guide link selection.'
  if (focus.trim().length>180 || /[\p{C}\p{Z}]/u.test(focus.trim().replaceAll(' ','')) ||
      /\/\/|\bwww\.|\b(?:https?|ftp|file|mailto|javascript):/i.test(focus.normalize('NFKC')))
    return 'Use up to 180 characters of plain text without links.'
}

type Props = {
  value:BrowserOptions
  change:(options:BrowserOptions)=>void
  pages?:number
}

// A page count identifies a research budget. Research uses the approved topic
// to choose links and never takes a second navigation instruction.
export function BrowserPicker({value,change,pages}:Props) {
  const research=pages!==undefined
  const restricted=research && pages<2
  const {browser,focus}=value
  return <section className="browserPicker">
    <label className="browserMethod">
      <span>Page reader</span>
      <select aria-label="Page reader" disabled={restricted} value={browser??'static'}
        onChange={event=>change({browser:event.target.value==='static'?undefined:event.target.value as BrowserMode,focus:undefined})}>
        <option value="static">Text only</option>
        <option value="render">{research?'Retry':'Render'} · Playwright</option>
        <option value="navigate">Follow links · Agent Browser</option>
      </select>
    </label>
    {restricted && <small>Allow at least two page reads to enable browser options.</small>}
    {browser==='navigate' && !research && <label className="browserFocus">
      Public goal
      <input maxLength={180} spellCheck={false} autoCorrect="off" autoCapitalize="none" autoComplete="off"
        placeholder="Find warranty terms" value={focus??''} onChange={event=>change({browser,focus:event.target.value})}/>
    </label>}
    {browser && <small>{browserScope(browser,research)} {research && browserNetwork}</small>}
  </section>
}

export function BrowserApproval({job,disabled,approve,cancel}:{
  job:WebRequest;disabled:boolean;approve:()=>void;cancel:()=>void
}) {
  if (!job.browser) return null
  return <div className="browserApproval">
    <p>{browserScope(job.browser)}</p>
    <div className="browserAddress">
      <b>Public URL</b>{job.value}
      {job.focus && <><b>Public goal</b>{job.focus}</>}
    </div>
    <p>{browserNetwork}</p>
    <small>The site sees your IP address and requested URLs, including query parameters. Your chat and files stay on this Mac.</small>
    <div className="confirm">
      <button className="outline" onClick={cancel}>Cancel</button>
      <button className="approve" disabled={disabled} onClick={approve}>Allow once</button>
    </div>
  </div>
}
