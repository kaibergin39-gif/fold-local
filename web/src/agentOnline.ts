import type { Step } from './agentGraph'
import type { BrowserMode, Turn } from './client'
import { browserLabel, browserNetwork, browserScope, focusProblem, navigationNote } from './BrowserOptions'

// The worker enforces public DNS and checks every redirect. Reject obvious
// mistakes here too, before displaying a request for approval.
function publicLink(value:string) {
  const authority=/^https:\/\/([^/?#]+)/i.exec(value)?.[1]
  if (!authority || /[@%]/.test(authority) || /[\s\\\p{C}]/u.test(value)) return false
  try {
    const url=new URL(value)
    const host=url.hostname.replace(/\.$/,'')
    if (url.port || url.username || url.password) return false
    if (host.startsWith('[')) return /^\[[23][0-9a-f]{3}:/.test(host)
    if (/^[\d.]+$/.test(host))
      return !/^(?:0|127|10|169\.254|192\.168|172\.(?:1[6-9]|2\d|3[01]))\./.test(host)
    return host.includes('.') && !/\.(?:localhost|local|internal|lan|home|onion|arpa|invalid|test)$/.test(host)
  } catch {return false}
}

export function onlineIssue(s:Step) {
  const value=s.prompt.trim()
  const plain=value && !/[\p{C}\p{Z}]/u.test(value.replaceAll(' ',''))
  if (s.kind==='research') {
    const searches=s.searches??2, pages=s.pages??4
    if (!Number.isInteger(searches) || searches<1 || searches>4 ||
        !Number.isInteger(pages) || pages<0 || pages>8) return 'Choose 1–4 searches and 0–8 page reads.'
    if (s.browser && pages<2) return 'Allow at least two page reads to use a browser.'
    if (!plain || value.length<3 || value.length>400 ||
        /\/\/|\bwww\.|\b(?:https?|ftp|file|mailto|javascript):/i.test(value.normalize('NFKC')))
      return 'Enter a public topic on one line, 3–400 characters without links.'
  } else if (s.kind==='web' && s.webMode==='page') {
    if (!plain || value.length>4000 || !publicLink(value))
      return 'Use one public HTTPS link without credentials or a custom port.'
    if (s.browser==='navigate') return focusProblem(s.focus)
  } else if (s.kind==='web' && (!s.webMode || s.webMode==='search')) {
    if (s.browser) return 'Choose Read a page to use a browser.'
    if (!plain || value.length>300 || /^\/\/|:\/\//i.test(value))
      return 'Enter public keywords on one line, up to 300 characters. Choose Read a page for links.'
  } else return 'Choose Web browsing or Deep Research.'
}

export function onlineLabel(s:Step) {
  if (s.kind==='web' && s.browser) return s.browser==='navigate'?'Agent Browser · Up to 3 pages':'Playwright · One page'
  if (s.kind==='web') return s.webMode==='page'?'Read one public page':'One Mwmbl search'
  const searches=s.searches??2, pages=s.pages??4
  return searches+(searches===1?' search':' searches')+' · '+pages+(pages===1?' page read':' page reads')+
    (s.browser?' · '+browserLabel(s.browser):'')
}

// Build the preview and outgoing turn from the same frozen public values. Do
// not accept upstream output or any chat, project, skill or attachment here.
export function onlineRequest(s:Step) {
  const issue=onlineIssue(s)
  if (issue) throw new Error(issue)
  const value=s.prompt.trim()
  const request:Turn={id:'public',mode:'chat',prompt:'',answer:''}
  const review={kind:'online' as const,title:'',detail:'',text:value}
  if (s.kind==='research') {
    const searches=s.searches??2, pages=s.pages??4
    request.mode='research'
    request.research={mode:'deep',topic:value,searches,pages,browser:s.browser}
    request.prompt=value
    review.title='Approve Deep Research?'
    review.detail='Fold sends queries based on this topic to Mwmbl. '+
      (pages?'It opens public results automatically. ':'It uses search excerpts only. ')+
      'Failed attempts count toward the limits.'
    review.text=value+'\n\nMaximum per run · '+onlineLabel(s)
  } else {
    const kind=s.webMode??'search'
    const focus=s.browser==='navigate'?s.focus?.trim():undefined
    request.web={kind,value,browser:s.browser,focus}
    request.detail='balanced'
    request.prompt=focus || (kind==='page'?'Summarize this page.':'Summarize what the search excerpts support about '+value+'. Cite each claim and flag uncertainties.')
    review.title=s.browser?'Review browser access':kind==='page'?'Read this public page?':'Search the web?'
    if (focus) review.text+='\n\nPublic goal · '+focus
    review.detail=kind==='page'?'Fold will request this address, including any query parameters.':'Fold will send these keywords to Mwmbl and use the search excerpts.'
  }
  review.detail+=s.browser?' '+browserScope(s.browser,s.kind==='research')+' '+browserNetwork:' A lookup can follow up to four redirects.'
  return {request,review}
}

export type WebReference={title:string;url:string;read:boolean;excerpt:string;browser?:BrowserMode}

export function referenceLabel(s:WebReference) {
  return s.browser ? browserLabel(s.browser) : s.read?'Page read':'Search excerpt'
}

export function onlineResult(turn:Turn) {
  if (!turn.sources?.length || !turn.answer.trim()) throw new Error('No sourced answer came back. Check the public request and try again.')
  const sources:WebReference[]=turn.sources.map(s=>{
    if (!publicLink(s.url)) throw new Error('A source did not have a public HTTPS address.')
    return {title:s.title.replace(/[\p{C}\u2028\u2029]/gu,' '),url:s.url,read:s.read??turn.web?.kind==='page',
      browser:s.browser,excerpt:s.writerExcerpt||s.excerpt}
  })
  const refs=sources.map((s,i)=>'['+(i+1)+'] '+s.title+' · '+referenceLabel(s)+' · '+s.url)
  const credit=turn.research || turn.web?.kind==='search' ? '\n\nSearch via Mwmbl · CC BY-NC-SA 4.0' : ''
  const notice=turn.web?.browser==='navigate'?navigationNote(sources.length,turn.usage?.pages):''
  const output=turn.answer.trim()+(notice?'\n\n'+notice:'')+'\n\n## Sources\n'+refs.join('\n')+credit
  const label=turn.research?(turn.usage?.searches??0)+'/'+turn.research.searches+' searches · '+
    (turn.usage?.pages??0)+'/'+turn.research.pages+' page reads':sources.length+(sources.length===1?' source':' sources')
  const incomplete=turn.research && /^### Research limits$/m.test(turn.answer)
  return {output,sources,message:(incomplete?'Incomplete report · ':'')+label}
}
