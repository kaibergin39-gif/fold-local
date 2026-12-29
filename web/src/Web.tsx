import { ArrowUpRightIcon, BookOpenIcon, CaretDownIcon, GlobeIcon, LinkIcon, MagnifyingGlassIcon, XIcon } from '@phosphor-icons/react'
import type {BrowserOptions, Source, Turn, WebRequest} from './client'
import { BrowserPicker, browserLabel, focusProblem } from './BrowserOptions'
import { incompleteReport, reportCitations } from './Research'
import './web.css'

export function webRequest(raw: string, options?:BrowserOptions): WebRequest {
  const value = raw.trim()
  // A reader can be chosen before typing. Never send a partial address
  // or other text to search while the user is preparing a browser request.
  if (options?.browser) return {value, kind:'page', browser:options.browser,
    focus:options.browser==='navigate' ? options.focus?.trim() : undefined}
  return {value, kind:/^https:\/\//i.test(value) ? 'page' : 'search'}
}

export function webProblem({kind, value,browser,focus}: WebRequest) {
  if (!value) return ''
  if (kind === 'page') {
    if (!/^https:\/\//i.test(value)) return 'Enter a public https:// link or choose Text only to search.'
    try {
      const url = new URL(value)
      if (url.protocol==='https:' && !url.username && !url.password && !url.port && !/[\s\\]/.test(value))
        return browser==='navigate' ? focusProblem(focus)??'' : ''
    } catch { /* show a single instruction for invalid links */ }
    return 'Use one public HTTPS link without credentials or a custom port.'
  }
  if (/^[a-z][a-z0-9+.-]*:|^\/\/|:\/\//i.test(value)) return 'Paste one public HTTPS link, or use keywords without a link.'
  return value.length > 300 ? 'Shorten the search to 300 characters.' : ''
}

type Props = {
  draft: string
  options?: BrowserOptions
  change: (v:BrowserOptions) => void
  setDraft: (v?:string) => void
  submit: () => void
}

export function WebField({draft,options,change,setDraft,submit}: Props) {
  const job = webRequest(draft, options)
  const problem = webProblem(job)
  const page = job.kind === 'page'
  return <div className="webField" onKeyDown={event=>{
    if (!(event.target instanceof HTMLInputElement) || event.nativeEvent.isComposing) return
    if (event.key === 'Escape') setDraft()
    if (event.key === 'Enter') {
      event.preventDefault()
      submit()
    }
  }}>
    <div>
      {page ? <LinkIcon size={18}/> : <MagnifyingGlassIcon size={18}/>}
      <input aria-label="Web search or HTTPS link" aria-describedby="webHint" autoFocus autoComplete="off"
        spellCheck={false} autoCorrect="off" autoCapitalize="none" maxLength={8192}
        placeholder={job.browser ? 'Paste a public https:// link' : 'Search the web or paste an HTTPS link'} value={draft}
        onChange={event => setDraft(event.target.value)}/>
      <button aria-label="Turn off web" title="Turn off web" onClick={() => setDraft()}><XIcon size={16}/></button>
    </div>
    <BrowserPicker value={options??{}} change={change}/>
    <p id="webHint" className={problem ? 'invalid' : ''}>{problem || (!job.value && !job.browser
      ? 'Choose Playwright or Agent Browser for HTTPS links. Keyword searches go to Mwmbl.'
      : job.browser
      ? 'Review access when you send. Instructions and files stay on this Mac.'
      : page
      ? 'Only this link goes to the website. Your instructions and files stay local.'
      : 'Only this search goes to Mwmbl. Your instructions and files stay local.')}</p>
  </div>
}

export type ReviewWeb = (value:string, question?:string, render?:boolean) => void

export function MissingArticle({turn, review}: {turn:Turn; review:ReviewWeb}) {
  if (turn.web?.kind !== 'page' || !turn.error?.startsWith('Page not found.')) return null
  const {value} = turn.web
  let title:string
  try {
    const url = new URL(value)
    if (!/(^|\.)wikipedia\.org$/.test(url.hostname) || !url.pathname.startsWith('/wiki/')) return null
    // Keep URL parameters, fragment and the local prompt out of the public field.
    title = decodeURIComponent(url.pathname.slice(6)).replaceAll('_', ' ').trim()
    if (!title || /[\p{C}:/\\?#]/u.test(title) || webProblem({kind:'search',value:title})) return null
  } catch { return null }
  const prompt = turn.prompt === 'Summarize this page.' ? undefined : turn.prompt.replace(value, title)
  return <button className="retry" title="Review search terms before sending" onClick={() => review(title,prompt)}>
    <MagnifyingGlassIcon/>Search by title</button>
}

function host(source: Source) {
  return new URL(source.url).hostname.replace(/^www\./,'')
}

function provenance(s:Source) {
  if (s.browser) return ' · '+browserLabel(s.browser)
  return s.read === undefined ? '' : s.read ? ' · Page read' : ' · Search excerpt'
}

export function Sources({sources, search, review}: {sources:Source[]; search:boolean; review:ReviewWeb}) {
  const sites = [...new Set(sources.map(host))]
  return <details className="sources">
    <summary>
      <GlobeIcon size={16}/>
      <b>{sources.length} {sources.length === 1 ? 'source' : 'sources'}</b>
      <span className="truncate">{sites.slice(0, 2).join(' · ')}</span>
      {sites.length > 2 && <span>+{sites.length - 2}</span>}
      <CaretDownIcon size={13}/>
    </summary>
    <ol>{sources.map((s, i) => <li key={s.url}>
      <span className="refNum">{i+1}</span>
      <div>
        <a href={s.url} target="_blank" rel="noopener noreferrer nofollow" title={s.url}>{s.title} <ArrowUpRightIcon size={14}/></a>
        <div className="site">{host(s)}<b>{provenance(s)}</b></div>
        {s.excerpt.length > 700 ? <details className="passages">
          <summary>View selected passages</summary><p>{s.excerpt}</p>
        </details> : <p>{s.excerpt}</p>}
        {search && !s.read && <button title="Review this link before reading" onClick={() => review(s.url)}>
          <BookOpenIcon size={15}/>Read in Fold</button>}
      </div>
    </li>)}</ol>
    {search && <small>Search excerpts via Mwmbl · CC BY-NC-SA 4.0</small>}
  </details>
}

export function withSources(t:Turn) {
  if (t.projectContext?.matches.length) {
    const refs=t.projectContext.matches.map((m,i)=>
      (i+1)+'. `'+m.name.replace(/[`\r\n]/g,' ')+'` · Passage '+m.section)
    return t.answer+'\n\n## Project sources\n\n'+refs.join('\n')
  }
  if (!t.sources?.length) return t.answer
  const refs = t.sources.map((s, i) => (i+1) + '. <' + s.url + '>' +
    provenance(s) +
    (t.research ? ' · `' + s.title.replace(/[`\r\n]/g, ' ') + '`' : '')).join('\n')
  const license = t.research || t.web?.kind === 'search' ? '\n\nSearch via [Mwmbl](https://developer.mwmbl.org/terms/) · CC BY-NC-SA 4.0' : ''
  if (!t.research) return t.answer + '\n\n## Sources\n\n' + refs + license
  const {cited,counts} = reportCitations(t)
  const name = t.research.mode==='deep' ? 'Fold Deep Research' : 'Fold research'
  const heading = '# ' + name + (incompleteReport(t) ? ' · Incomplete' : '') + '\n\n' +
    t.prompt.replace(/[\\<>\[\]*_#`]/g,'\\$&') + '\n\n' +
    (t.usage?.searches ?? 0) + ' of ' + t.research.searches + ' searches · ' +
    (t.usage?.pages ?? 0) + ' of ' + t.research.pages + ' page reads' +
    (counts ? ' · Cites ' + counts : '') + '\n\n'
  // Keep the text readable in a plain editor. Markdown readers resolve each
  // numbered reference to its original URL, even with multiple IDs per claim.
  const definitions = t.sources.flatMap((s,i)=>cited.has(i+1) ? ['['+(i+1)+']: <'+s.url+'>'] : [])
  const body = t.answer
    .replace(/!?\[([^\[\]\n]*)\]\([^\n)]*\)/g,'$1')
    .replace(/<(?=[!/a-z])/gi,'&lt;')
    .replace(/!(?=\[)/g,'! ')
    .replace(/\[(\d+(?:,\s*\d+)*)\]/g,(_,ids:string)=>'['+ids.split(/,\s*/).join('] [')+']')
  return heading + body + '\n\n## Sources\n\n' + refs + license +
    (definitions.length ? '\n\n' + definitions.join('\n') : '')
}
