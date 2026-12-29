import {reusable, type Turn} from './client'

// The embedded server doesn't expose a tokenizer. Count ASCII prose at ~3 characters
// per token, allow extra room for other scripts, and enforce the API's separate limits.
const bytes = new TextEncoder()
function tokens(s:string) {
  // Match Python's character count for supplementary Unicode (e.g. emoji).
  const length = s.length - (s.match(/[\u{10000}-\u{10ffff}]/gu)?.length || 0)
  return Math.ceil(length / 3 + (bytes.encode(s).length - length) * .75)
}
function cost(turn:Turn) {
  const attachment = turn.file ? JSON.stringify(turn.file) : ''
  const text = attachment + turn.prompt + turn.answer + (turn.web?.value || '')
  return {size:text.length + (attachment ? 48 : 1), tokens:tokens(text)+32}
}

function extract(text:string, question:string) {
  const terms = new Set(question.toLowerCase().match(/[\p{L}\d_-]{3,}/gu)?.slice(0,80))
  const chunks = []
  for (let start=0; start<text.length; start+=600) {
    const part=text.slice(start,start+600)
    const words=new Set(part.toLowerCase().match(/[\p{L}\d_-]{3,}/gu))
    const score=[...terms].filter(t=>words.has(t)).length
    chunks.push({start,part,score})
  }
  return chunks.sort((a,b)=>b.score-a.score).slice(0,2).sort((a,b)=>a.start-b.start)
    .map(c=>'[Excerpt at character '+(c.start+1)+']\n'+c.part).join('\n…\n')
}

export function budget(turns:Turn[], think:boolean) {
  const last = turns.at(-1)!
  if (last.mode==='image' || last.mode==='research') return
  const reserve=think || last.detail==='detailed' ? 4096 : 3072
  // Leave space for instructions, tools and the references added on the server.
  const available=32768-reserve-4096-(last.web || last.page ? 8192 : last.project ? 4096 : 0)
  const prior=turns.slice(0,-1).filter(t=>reusable(t,last.project) && !t.error && t.answer.trim())
  const latest=cost(last)
  if (last.skills?.length) {
    latest.tokens+=32+tokens(JSON.stringify(last.skills.map(({name,instructions})=>({name,instructions}))))
  }
  const history=prior.map(cost)
  const estimated=latest.tokens+history.reduce((s,c)=>s+c.tokens,0)
  if (prior.length<=50 && estimated<=available && latest.size+history.reduce((s,c)=>s+c.size,0)<=64000 &&
      !prior.some(t=>t.answer.length>32000 || t.prompt.length+(t.web?.value.length||0)+1>32000)) return

  const kept:Turn[]=[]
  let total=latest.tokens, size=latest.size
  for (const t of prior.reverse()) {
    if (kept.length===50 || t.answer.length>32000 || t.prompt.length+(t.web?.value.length||0)+1>32000) break
    const shortened=t.file && t.file.text.length>1400
      ? {...t,file:{...t.file,text:extract(t.file.text,last.prompt)}} : t
    const c=cost(shortened)
    if (total+c.tokens>available || size+c.size>64000) break
    kept.unshift(shortened)
    total+=c.tokens
    size+=c.size
  }
  const excerpts=kept.flatMap(t=>t.file && t.file.text.startsWith('[Excerpt at character ') ? [t.file] : [])
  return {estimated,reserve,available,excerpts,omitted:prior.length-kept.length,
    tooLarge:latest.tokens>available || latest.size>64000,compact:[...kept,last]}
}
export type BudgetReview = NonNullable<ReturnType<typeof budget>> & {retry:boolean; expand:boolean}
