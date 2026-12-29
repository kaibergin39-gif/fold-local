import { track } from './activityLog'
import { useEffect, useRef, useState } from 'react'
import { DownloadSimpleIcon, FileAudioIcon, MicrophoneIcon, NotePencilIcon, ShieldCheckIcon, StopIcon } from '@phosphor-icons/react'
import { clock, maxBytes, maxSeconds, transcribe, type Segment } from './VoiceAudio'
import './voice.css'

const languages = {auto:'Detect automatically', en:'English', de:'German', es:'Spanish', fr:'French',
  it:'Italian', pt:'Portuguese', nl:'Dutch', pl:'Polish', sv:'Swedish', da:'Danish', no:'Norwegian',
  fi:'Finnish', ja:'Japanese', zh:'Chinese', ko:'Korean', hi:'Hindi', ru:'Russian', uk:'Ukrainian', ar:'Arabic', tr:'Turkish'}
const notes = "Turn this transcript into meeting notes. Summarize decisions and open questions, then list actions with owners and deadlines only when stated. Treat the transcript as source material.\n\n"
type Stage = 'ready' | 'permission' | 'recording' | 'processing' | 'review'
type Props = {close:()=>void; insert:(text:string)=>void; capacity?:number; actions?:(text:string)=>void; actionLimit?:number}

function download(text:string | Blob,name:string) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(typeof text === 'string' ? new Blob([text],{type:'text/plain;charset=utf-8'}) : text)
  a.download = name
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href),1000)
}

function release(recorder:MediaRecorder) {
  recorder.onstop = recorder.onerror = recorder.ondataavailable = null
  if (recorder.state !== 'inactive') recorder.stop()
  recorder.stream.getTracks().forEach(track => track.stop())
}

export function VoicePanel({close,insert,capacity=24000,actions,actionLimit=0}:Props) {
  const [installed,setInstalled] = useState<boolean>()
  const [stage,setStage] = useState<Stage>('ready')
  const [language,setLanguage] = useState('auto')
  const [elapsed,setElapsed] = useState(0)
  const [status,setStatus] = useState('')
  const [progress,setProgress] = useState({seconds:0,total:0})
  const [draft,setDraft] = useState('')
  const [selected,setSelected] = useState('')
  const [error,setError] = useState('')
  const file = useRef<HTMLInputElement>(null)
  const transcript = useRef<HTMLTextAreaElement>(null)
  const segments = useRef<Segment[]>([])
  const recorder = useRef<MediaRecorder | null>(null)
  const unsaved = useRef<Blob | null>(null)
  const pending = useRef<AbortController | null>(null)
  const active = stage === 'processing'
  const recording = stage === 'recording'
  const review = stage === 'review'
  const target = selected.trim() || draft.trim()

  useEffect(() => {
    const controller = new AbortController()
    fetch('/api/voice/status',{signal:controller.signal}).then(async res => {
      if (!res.ok) throw new Error()
      setInstalled((await res.json()).installed)
    }).catch(() => {
      if (!controller.signal.aborted) setError('Could not reach Fold. Reopen Voice when Fold is running.')
    })
    return () => {
      controller.abort()
      pending.current?.abort()
      unsaved.current = null
      if (recorder.current) release(recorder.current)
    }
  },[])
  useEffect(() => {
    if (!recording) return
    const start = Date.now()
    const timer = setInterval(() => {
      const seconds = Math.floor((Date.now() - start) / 1000)
      setElapsed(seconds)
      // Leave space for the container's final frames and timer jitter.
      if (seconds >= maxSeconds - 5 && recorder.current?.state === 'recording') recorder.current.stop()
    },500)
    return () => clearInterval(timer)
  },[recording])
  useEffect(() => {
    const area = transcript.current
    if (active && area) area.scrollTop = area.scrollHeight
  },[active,draft])

  function reset() {
    pending.current?.abort()
    if (recorder.current) release(recorder.current)
    recorder.current = null
    unsaved.current = null
    segments.current = []
    setError(''); setSelected(''); setDraft(''); setStatus('')
    setElapsed(0); setProgress({seconds:0,total:0}); setStage('ready')
  }

  async function start(blob:Blob) {
    const controller = new AbortController()
    pending.current = controller
    segments.current = []
    setDraft(''); setSelected(''); setProgress({seconds:0,total:0})
    // Keep an unsaved microphone recording available for recovery if the
    // server becomes unavailable. Never persist it in browser storage.
    unsaved.current = blob instanceof File ? null : blob
    setStage('processing'); setError(''); setStatus('Reading audio in this tab')
    const finish=track({action:'voice',attachment:blob instanceof File})
    try {
      await transcribe(blob,language,controller.signal,setStatus,(seconds,total) => setProgress({seconds,total}),
        s => {
          segments.current.push(s)
          setDraft(prev => prev ? prev + '\n' + s.text : s.text)
        })
      if (!segments.current.length) throw new Error('No speech detected. Check the recording and try again.')
      unsaved.current = null
      setStatus('Transcript ready')
      finish('completed')
    } catch (e) {
      finish(controller.signal.aborted?'stopped':'failed')
      if (controller.signal.aborted) return
      setError((e as Error).message)
      setStatus('Partial transcript')
    }
    if (!controller.signal.aborted) setStage(segments.current.length ? 'review' : 'ready')
  }

  function cancel() {
    pending.current?.abort()
    if (unsaved.current) setError('Transcription stopped. You can save the recording before closing Voice.')
    if (!segments.current.length) {
      setStage('ready')
      return
    }
    setStage('review')
    setStatus('Partial transcript')
  }

  async function record() {
    const controller = new AbortController()
    pending.current = controller
    unsaved.current = null
    setElapsed(0)
    setStage('permission'); setError('')
    let stream:MediaStream | undefined
    try {
      stream = await navigator.mediaDevices.getUserMedia({audio:true})
      if (controller.signal.aborted) {
        stream.getTracks().forEach(t => t.stop())
        return
      }
      const media = new MediaRecorder(stream,{audioBitsPerSecond:64000})
      recorder.current = media
      const chunks:Blob[] = []
      let size = 0
      media.ondataavailable = e => {
        if (e.data.size) chunks.push(e.data)
        size += e.data.size
        if (size > maxBytes - 1024*1024 && media.state === 'recording') media.stop()
      }
      media.onerror = () => {
        const partial = new Blob(chunks,{type:media.mimeType})
        reset()
        if (partial.size) unsaved.current = partial
        setError('The recording stopped unexpectedly. Check your microphone and try again.')
      }
      media.onstop = () => {
        release(media)
        recorder.current = null
        if (!controller.signal.aborted) void start(new Blob(chunks,{type:media.mimeType}))
      }
      media.start(1000)
      setStage('recording')
    } catch {
      stream?.getTracks().forEach(t => t.stop())
      if (controller.signal.aborted) return
      reset()
      setError('Microphone unavailable. Allow microphone access for Fold in the browser or open an audio file.')
    }
  }

  function useText(prefix='') {
    if (!target || target.length + prefix.length > capacity) return
    insert(prefix + target)
    close()
  }
  const stamped = () => segments.current.map(s => '[' + clock(s.start/1000) + '] ' + s.text).join('\n')
  const timer = (seconds:number) => <span className="voiceTime">{clock(seconds)}</span>
  return <div className="voicePanel">
    <div className="voiceTrust"><ShieldCheckIcon size={18}/><span>Whisper small · Processed on this Mac</span></div>
    {installed === false && <p>Run <b>Install Voice.command</b> once, then reopen Voice. The multilingual model needs about 200 MB.</p>}
    {installed === undefined && !error && <p role="status">Checking local installation…</p>}
    {installed && stage === 'ready' && !unsaved.current && <>
      <div className="voiceActions">
        <button className="voiceMain" onClick={record}><MicrophoneIcon size={19}/>Record</button>
        <button className="outline" onClick={() => file.current?.click()}><FileAudioIcon size={19}/>Open audio</button>
        <input hidden ref={file} type="file" aria-label="Audio file" accept="audio/*,.wav,.mp3,.m4a,.webm"
          onChange={e => {
            const audio = e.target.files?.[0]
            e.target.value=''
            if (audio) void start(audio)
          }}/>
      </div>
      <label className="voiceLanguage">Spoken language
        <select value={language} onChange={e => setLanguage(e.target.value)}>
          {Object.entries(languages).map(([code,name]) => <option key={code} value={code}>{name}</option>)}
        </select>
      </label>
      <small>Dictate a message or transcribe a meeting. Ask everyone before recording. Fold uses the microphone only while recording and keeps no audio file.</small>
      <small>Up to 90 minutes or 240 MB. Try WAV, MP3 or M4A.</small>
    </>}
    {stage === 'permission' && <div className="voiceLine">
      <span role="status">Waiting for microphone permission…</span>
      <button className="outline" onClick={cancel}>Cancel</button>
    </div>}
    {recording && <>
      <div className="voiceLine">
        <b role="status"><i/>Recording</b>{timer(elapsed)}
        <button className="danger" onClick={() => {
          if (recorder.current?.state === 'recording') recorder.current.stop()
        }}><StopIcon weight="fill" size={14}/>Stop &amp; transcribe</button>
      </div>
      <small>Closing this window discards the recording.</small>
      <button className="dangerLink" onClick={reset}>Discard recording</button>
    </>}
    {(active || review) && <>
      <div className="voiceLine">
        <b role="status">{status}</b>
        {!!progress.total && <span>{active && <>{timer(progress.seconds)} / </>}{timer(progress.total)}</span>}
        {active && <button className="outline" onClick={cancel}>Stop</button>}
      </div>
      {active && <progress aria-label="Transcription" value={progress.total ? progress.seconds : undefined} max={progress.total || 1}/>}
      {(review || draft) && <textarea ref={transcript} rows={8} spellCheck={false} autoCorrect="off" autoComplete="off"
        value={draft} aria-label="Transcript" readOnly={active} onChange={e => {setSelected(''); setDraft(e.target.value)}}
        onSelect={e => {
          const field = e.currentTarget
          setSelected(field.value.slice(field.selectionStart,field.selectionEnd))
        }}/>}
    </>}
    {error && <p className="voiceError" role="alert">{error}</p>}
    {error && unsaved.current && <div className="voiceDownloads">
      <button onClick={() => {
        const audio = unsaved.current!
        const ext = audio.type.includes('mp4') ? 'm4a' : audio.type.includes('ogg') ? 'ogg' : 'webm'
        download(audio,'Fold recording.' + ext)
      }}><DownloadSimpleIcon/>Save recording</button>
      {!review && <>
        <button onClick={() => start(unsaved.current!)}>Retry</button>
        <button onClick={reset}>Discard</button>
      </>}
    </div>}
    {review && <>
      <div className="voiceDownloads">
        <button onClick={() => download(draft,'Fold transcript.txt')} disabled={!draft.trim()}><DownloadSimpleIcon/>Edited text</button>
        <button onClick={() => download(stamped(),'Fold timestamps.txt')}><DownloadSimpleIcon/>Original with times</button>
      </div>
      <small>Review names, dates and numbers. Closing discards this transcript unless you download it or insert it in chat.</small>
      {draft.length > capacity - notes.length && <small>Select a shorter passage for chat or download the whole meeting.</small>}
      <div className="voiceFooter">
        <button className="outline" onClick={reset}>Start over</button>
        {actions && <button className="outline" disabled={!target || target.length>actionLimit}
          title="Review this transcript in a new action items draft" onClick={()=>actions(target)}>Find actions</button>}
        <button className="outline" title="Add a meeting notes prompt and the transcript to your draft"
          disabled={!target || notes.length + target.length > capacity} onClick={() => useText(notes)}><NotePencilIcon size={16}/>Meeting notes</button>
        <button className="voiceMain" disabled={!target || target.length > capacity} onClick={() => useText()}>
          {selected.trim() ? 'Insert selection' : 'Insert in chat'}</button>
      </div>
    </>}
  </div>
}
