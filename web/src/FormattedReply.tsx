import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Children, type ReactNode } from 'react'
import type {Source, ProjectContext} from './client'

type Props = {
  answer:string
  sources?:Source[]
  passages?:ProjectContext['matches']
  showPassage?:(index:number)=>void
}

// Links only come from numbered worker results. Keep model-authored URLs inert.
export default function FormattedReply({answer, sources, passages, showPassage}:Props) {
  function citations(children:ReactNode) {
    if (!sources?.length && !passages?.length) return children
    return Children.map(children, child => typeof child !== 'string' ? child :
      child.split(/(\[\d+(?:,\s*\d+)*\])/).map((text, i) => {
        if (i % 2 === 0) return text
        return text.slice(1,-1).split(/,\s*/).map((id,j) => {
          const index = Number(id)-1
          const local = passages?.[index]
          if (local && showPassage) return <button key={i+'-'+j} type="button" className="cite"
            title={local.name+' · Passage '+local.section} onClick={()=>showPassage(index)}>[{id}]</button>
          const source = sources?.[index]
          return source ? <a key={i + '-' + j} className="cite" href={source.url}
            target="_blank" rel="noopener noreferrer nofollow"
            title={new URL(source.url).hostname + ' · ' + source.title}>[{id}]</a> : '[' + id + ']'
        })
      }))
  }
  return <Markdown remarkPlugins={[remarkGfm]} skipHtml components={{
    p: ({children}) => <p>{citations(children)}</p>,
    li: ({children, className}) => <li className={className}>{citations(children)}</li>,
    td: ({children}) => <td>{citations(children)}</td>,
    strong: ({children}) => <strong>{citations(children)}</strong>,
    em: ({children}) => <em>{citations(children)}</em>,
    img: ({alt}) => <span>{alt}</span>,
    a: ({children}) => <span>{children}</span>,
    table: ({children}) => <div className="tableWrap"><table>{children}</table></div>,
  }}>{answer}</Markdown>
}
