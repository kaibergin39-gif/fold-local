import { useEffect, useRef, useState } from 'react'
import { ArrowsOutSimpleIcon, CaretDownIcon, CheckIcon, CircleNotchIcon, DownloadSimpleIcon,
  ImageIcon, ImagesIcon, PencilSimpleIcon, SlidersHorizontalIcon, XIcon } from '@phosphor-icons/react'
import type { ImageOptions, Picture, Progress, Turn } from './client'
import './pictures.css'

export const sizes = {
  draft: {square: '512 × 512', landscape: '640 × 416', portrait: '416 × 640'},
  standard: {square: '768 × 768', landscape: '960 × 640', portrait: '640 × 960'},
  large: {square: '1024 × 1024', landscape: '1216 × 832', portrait: '832 × 1216'},
}
export const samples = [
  {label:'Product photo', prompt:'Studio photograph of a sculptural cobalt blue ceramic vase on a pale limestone plinth. Long shadows from warm morning light, fine matte texture, minimalist editorial composition.'},
  {label:'Slide illustration', prompt:'Editorial paper-cut illustration for a presentation, a blue origami bird in flight on the right, layered mountains in soft indigo hues along the bottom. White space for a title on the left. No text.'},
  {label:'Landscape', prompt:'Wide photograph of a quiet alpine lake, a red wooden cabin tucked into the pines on the shore. A thin mist hovers over the still water. Early morning sunlight on the snowy peaks, soft film grain.'},
]

function useImage(file: Blob) {
  const [url, setUrl] = useState('')
  useEffect(() => {
    const src = URL.createObjectURL(file)
    setUrl(src)
    return () => URL.revokeObjectURL(src)
  }, [file])
  return url
}

export function Preview({file}: {file: Blob}) {
  const url = useImage(file)
  return url ? <img className="thumb" src={url} alt="Reference"/> : null
}

type ControlProps = {
  options: ImageOptions
  change: (o: ImageOptions) => void
  pick: () => void
}

export function ImageControls({options, change, pick}: ControlProps) {
  const [advanced, setAdvanced] = useState(false)
  const {shape, size, seed} = options
  return <>
    <button className="tool referenceButton" aria-label="Reference" title="Add a PNG, JPEG or WebP reference" onClick={pick}>
      <ImagesIcon/><span>Reference</span>
    </button>
    <label className="shape">
      <select aria-label="Image shape" value={shape}
        onChange={e => change({...options, shape:e.target.value as ImageOptions['shape']})}>
        <option value="square">Square</option><option value="landscape">Landscape</option>
        <option value="portrait">Portrait</option>
      </select>
      <CaretDownIcon size={12}/>
    </label>
    <button className="tool optionsButton" aria-label="Image settings" aria-expanded={advanced}
      onClick={() => setAdvanced(!advanced)} title="Resolution and seed">
      <SlidersHorizontalIcon/>{sizes[size][shape]}
    </button>
    {advanced && <div className="advanced">
      <label>Resolution<select aria-label="Resolution" value={size}
        onChange={e => change({...options, size:e.target.value as ImageOptions['size']})}>
        <option value="draft">Small · {sizes.draft[shape]}</option>
        <option value="standard">Medium · {sizes.standard[shape]}</option>
        <option value="large">Large · {sizes.large[shape]}</option>
      </select></label>
      <label>Seed<input aria-label="Seed" inputMode="numeric" placeholder="Random" maxLength={10} value={seed}
        onChange={e => { if (/^\d*$/.test(e.target.value)) change({...options, seed:e.target.value}) }}/></label>
    </div>}
  </>
}

function Elapsed({timing}:{timing?:Turn['researchTiming']}) {
  const [start] = useState(() => timing?.start ?? performance.now())
  const [now, setNow] = useState(() => performance.now())
  useEffect(() => {
    if (timing?.end != null) return
    const timer = setInterval(() => setNow(performance.now()), 1000)
    return () => clearInterval(timer)
  }, [timing?.end])
  const seconds = Math.floor(((timing?.end ?? now) - start) / 1000)
  if (timing) return <span role="timer" aria-label="Research elapsed time" className="elapsed">
    {Math.floor(seconds/60)}:{String(seconds%60).padStart(2,'0')}
  </span>
  return seconds >= 3 ? <span className="elapsed">{seconds}s</span> : null
}

export function Activity({events, running, failed, timing}: {
  events: Progress[]; running:boolean; failed:boolean; timing?:Turn['researchTiming']
}) {
  const last = events.at(-1)!
  const short = events.length === 1 && !running && !failed
  if (short && !last.detail) return null
  return <div className="activity">
    <details>
      <summary>
        {running ? <CircleNotchIcon className="spin" size={16}/> : failed ? <XIcon size={15}/> : <CheckIcon size={16}/>}
        <span role="status">{running ? last.label : failed ? 'Activity' :
          events.length === 1 ? last.label : events.length + ' steps completed'}</span>
        {running && last.step != null && <span>{last.step} / {last.total}</span>}
        {(running || timing) && last.step == null && <Elapsed timing={timing}/>}
        <CaretDownIcon size={12}/>
      </summary>
      <ol>{events.map((event,i) => <li key={i}>
        {event.label}{event.detail && <small>{event.detail}</small>}
      </li>)}</ol>
    </details>
    {running && last.total && <progress aria-label="Image sampling steps" value={last.step} max={last.total}/>}
  </div>
}

export type Prepare = (prompt: string, options?: ImageOptions) => void

export function ImageResult({turn, picture, prepare}: {turn: Turn; picture: Picture; prepare: Prepare}) {
  const {file, seed, width, height, seconds} = picture
  const url = useImage(file)
  const dialog = useRef<HTMLDialogElement>(null)
  const download = <a className="imageLink" href={url} download={'Fold-' + seed + '.png'}>
    <DownloadSimpleIcon size={17}/> Download PNG</a>
  return <div className="imageResult">
    <button className="enlarge" title="View full image" aria-label="View full image"
      onClick={() => dialog.current?.showModal()}>
      {url && <img src={url} alt={turn.prompt} width={width} height={height}/>}
      <ArrowsOutSimpleIcon size={18}/>
    </button>
    <div className="pictureMeta">AI-generated · FLUX.3 Klein · {width} × {height} · Seed {seed} · {seconds}s</div>
    <div className="imageLinks">
      {download}
      <button onClick={() => prepare('', {...turn.options!, seed:'', reference:{name:'Fold-' + seed + '.png', file}})}>
        <PencilSimpleIcon size={16}/>Edit image</button>
      <button onClick={() => prepare(turn.prompt, {...turn.options!, seed:String(seed)})}>
        <ImageIcon size={16}/>Reuse prompt</button>
    </div>
    <dialog ref={dialog} className="lightbox" aria-label="Generated image"
      onClick={e => {if (e.target === e.currentTarget) dialog.current?.close()}}>
      <div>
        <div className="imageLinks">{download}
          <button className="icon" aria-label="Close preview" onClick={() => dialog.current?.close()}><XIcon/></button>
        </div>
        {url && <img src={url} alt={turn.prompt}/>}
      </div>
    </dialog>
  </div>
}
