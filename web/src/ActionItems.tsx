import { useId, useState } from 'react'
import { CalendarDotsIcon, CaretDownIcon, DownloadSimpleIcon, PencilSimpleIcon,
  QuotesIcon, UserIcon } from '@phosphor-icons/react'
import './actionItems.css'

export type ActionItem = {
  task: string
  owner: string | null
  due: string | null
  source: string | null
  completed?: boolean
}

export function actionSummary(items: ActionItem[]): string {
  if (!items.length) return 'All action items removed.'
  return items.map(({task, owner, due, completed}) =>
    `- [${completed ? 'x' : ' '}] ${task} · ${owner || 'Unassigned'} · ${due ? 'Due ' + due : 'No due date'}`
  ).join('\n')
}

function csvCell(value: string | null) {
  // Keep each item on one row. CSV quoting alone doesn't prevent formula evaluation.
  const text = (value ?? '').replace(/[\p{Cc}\u2028\u2029]+/gu, ' ').trim()
  const prefix = /^[\s\p{Cf}]*[=+@-]/u.test(text.normalize('NFKC')) ? "'" : ''
  return `"${prefix}${text.replaceAll('"', '""')}"`
}

function exportCsv(items: ActionItem[]) {
  const rows = [
    ['Status', 'Task', 'Owner', 'Due date', 'Original source'],
    ...items.map(item => [
      item.completed ? 'Done' : 'Open', item.task, item.owner, item.due, item.source,
    ]),
  ]
  const csv = rows.map(row => row.map(csvCell).join(',')).join('\r\n')
  const url = URL.createObjectURL(new Blob(['\uFEFF', csv], {type: 'text/csv;charset=utf-8'}))
  const link = document.createElement('a')
  link.download = 'Fold action items.csv'
  link.href = url
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

type Props = { items: ActionItem[]; onChange: (items: ActionItem[]) => void }

export function ActionItems({items, onChange}: Props) {
  const [editing, setEditing] = useState<number>()
  const [source, setSource] = useState<number>()
  const [removed, setRemoved] = useState<{index:number; item:ActionItem}>()
  const id = useId()
  const done = items.filter(item => item.completed).length

  function update(index: number, patch: Partial<ActionItem>) {
    onChange(items.map((item, i) => i === index ? {...item, ...patch} : item))
  }

  function finish(index: number) {
    setEditing(undefined)
    requestAnimationFrame(() => document.getElementById(`${id}-edit-${index}`)?.focus())
  }

  return <div className="actionItems">
    <div className="itemHead">
      <h3>Action items</h3>
      <span role="status">{items.length ? done + ' of ' + items.length + ' done' : actionSummary(items)}</span>
      {removed && <button className="undoItem" disabled={editing !== undefined} onClick={() => {
        const next = [...items]
        next.splice(removed.index, 0, removed.item)
        onChange(next)
        setSource(undefined)
        setRemoved(undefined)
      }}>Undo removal</button>}
      <button type="button" className="outline" disabled={editing !== undefined || !items.length}
        onClick={() => exportCsv(items)}><DownloadSimpleIcon size={16}/>Export CSV</button>
    </div>
    {items.length > 0 && <ul className="itemList">
      {items.map((item, index) => <li key={index}>
        <label className="itemCheck">
          <input type="checkbox" checked={!!item.completed}
            aria-label={`Mark ${item.task} ${item.completed ? 'incomplete' : 'complete'}`}
            onChange={e => update(index, {completed: e.target.checked})}/>
        </label>
        <div className="itemBody">
          {editing === index
            ? <form className="itemEditor" autoComplete="off" spellCheck={false}
                onKeyDown={e => {
                  if (e.key === 'Escape' && !e.nativeEvent.isComposing) {
                    e.stopPropagation()
                    finish(index)
                  }
                }}
                onSubmit={e => {
                  e.preventDefault()
                  const data = new FormData(e.currentTarget)
                  const field = (name: string) => String(data.get(name) || '').trim()
                  if (!field('task')) return
                  update(index, {task: field('task'), owner: field('owner') || null, due: field('due') || null})
                  finish(index)
                }}>
                <label>Task
                  <textarea name="task" defaultValue={item.task} maxLength={320} rows={1} required autoFocus
                    onChange={e => e.target.setCustomValidity(e.target.value.trim() ? '' : 'Enter a task.')}/>
                </label>
                <label>Owner<input name="owner" maxLength={120} defaultValue={item.owner ?? ''} placeholder="Unassigned"/></label>
                <label>Due date<input name="due" maxLength={120} defaultValue={item.due ?? ''} placeholder="No due date"/></label>
                <div>
                  <button type="button" className="removeItem" onClick={() => {
                    setRemoved({index, item})
                    setSource(undefined)
                    setEditing(undefined)
                    onChange(items.filter((_, i) => i !== index))
                  }}>Remove item</button>
                  <button type="button" onClick={() => finish(index)}>Cancel</button>
                  <button type="submit">Save</button>
                </div>
              </form>
            : <>
                <div className="itemTitle">
                  <span className={item.completed ? 'itemDone' : ''}>{item.task}</span>
                  <button type="button" className="icon" title="Edit item" aria-label={`Edit item ${index + 1}`}
                    id={`${id}-edit-${index}`} disabled={editing !== undefined} onClick={() => setEditing(index)}>
                    <PencilSimpleIcon size={17}/>
                  </button>
                </div>
                <div className="itemMeta">
                  <span title="Owner"><UserIcon size={15}/>{item.owner || 'Unassigned'}</span>
                  <span title="Due date"><CalendarDotsIcon size={15}/>{item.due || 'No due date'}</span>
                </div>
              </>}
          {item.source?.trim() ? <>
            <button type="button" className="itemSource" aria-expanded={source === index}
              aria-controls={`${id}-source-${index}`} onClick={() => setSource(source === index ? undefined : index)}>
              <QuotesIcon size={15}/>Source<CaretDownIcon size={12}/>
            </button>
            <blockquote id={`${id}-source-${index}`} hidden={source !== index}>
              <b>Original source</b>{item.source}
            </blockquote>
          </> : <span className="itemMeta">No verified quote</span>}
        </div>
      </li>)}
    </ul>}
  </div>
}
