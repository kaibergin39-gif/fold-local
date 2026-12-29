import Markdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Children, useMemo, useState, type ReactNode } from 'react'
import { CitationPreview, type Citation } from './Research'
import type {Source, ProjectContext} from './client'

type Props = {
  answer:string
  sources?:Source[]
  research?:boolean
  passages?:ProjectContext['matches']
  showPassage?:(index:number)=>void
}

function CitationLink({source,id,research}:{source:Source; id:string; research?:boolean}) {
  const [preview,setPreview] = useState<Citation>()
  return <>
    <a className="cite" href={source.url} target="_blank" rel="noopener noreferrer nofollow"
      aria-haspopup={research ? 'dialog' : undefined}
      onClick={research ? event=>{
        if (event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return
        event.preventDefault()
        const row = event.currentTarget.closest('tr')
        const claim = row ? [...row.cells].map(cell=>cell.textContent.trim()).join(' · ')
          : event.currentTarget.closest('p,li')?.textContent?.trim()
        setPreview({source,id:Number(id),claim})
      } : undefined}
      title={(research ? 'Preview source · ' : '') + new URL(source.url).hostname + ' · ' + source.title}>[{id}]</a>
    {preview && <CitationPreview citation={preview} close={()=>setPreview(undefined)}/>}
  </>
}

// Links only come from numbered worker results. Keep model-authored URLs inert.
function makeComponents({sources, research, passages, showPassage}:Omit<Props,'answer'>):Components {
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
          return source ? <CitationLink key={i+'-'+j} source={source} id={id} research={research}/> : '[' + id + ']'
        })
      }))
  }
  return {
    p: ({children}) => <p>{citations(children)}</p>,
    li: ({children, className}) => <li className={className}>{citations(children)}</li>,
    td: ({children}) => <td>{citations(children)}</td>,
    strong: ({children}) => <strong>{citations(children)}</strong>,
    em: ({children}) => <em>{citations(children)}</em>,
    img: ({alt}) => <span>{alt}</span>,
    a: ({children}) => <span>{children}</span>,
    table: ({children}) => <div className="tableWrap"><table>{children}</table></div>,
  }
}

export default function FormattedReply({answer, sources, research, passages, showPassage}:Props) {
  // Keep the citation dialog and keyboard focus intact as new sections arrive.
  const components = useMemo(()=>makeComponents({sources, research, passages, showPassage}),
    [sources, research, passages, showPassage])
  return <Markdown remarkPlugins={[remarkGfm]} skipHtml components={components}>{answer}</Markdown>
}
