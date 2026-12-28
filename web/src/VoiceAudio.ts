// Compressed files and their names stay in the tab. Whisper receives only
// bounded, mono PCM batches at 16 kHz, with no EXIF, media tags or paths.
const rate = 16000
export const maxSeconds = 90 * 60
export const maxBytes = 240 * 1024 * 1024
export type Segment = {start:number; end:number; text:string}
type Event = {segment?:Segment; status?:string; error?:string; done?:boolean}

export function clock(seconds:number) {
  const format = (n:number) => String(Math.floor(n)).padStart(2,'0')
  return (seconds >= 3600 ? format(seconds / 3600) + ':' : '') + format(seconds / 60 % 60) + ':' + format(seconds % 60)
}

async function decode(blob:Blob) {
  if (blob.size > maxBytes) throw new Error('Choose a recording up to 240 MB.')
  try {
    const context = new OfflineAudioContext(1,1,rate)
    return await context.decodeAudioData(await blob.arrayBuffer())
  } catch {
    throw new Error('Your browser could not decode this recording. Try a WAV, MP3 or M4A file.')
  }
}

// Keep each batch below the server limit. Prefer a quiet boundary in the
// last ten seconds to avoid cutting a word between long meeting sections.
function pcm(audio:AudioBuffer, offset:number) {
  let size = Math.min(rate * 290, audio.length - offset)
  const channels = Array.from({length:audio.numberOfChannels}, (_,i) => audio.getChannelData(i))
  const frames = new Int16Array(size)
  for (let i=0; i<size; i++) {
    let v = 0
    for (const data of channels) v += data[i+offset]
    frames[i] = Math.min(32767,Math.max(-32768,v * 32768 / channels.length))
  }
  if (size + offset < audio.length) {
    const width = rate / 10
    let best = Infinity
    for (let i=size-width; i>=rate*280; i-=width) {
      let energy = 0
      for (let j=i; j<i+width; j++) energy += Math.abs(frames[j])
      if (energy < best) {
        best = energy
        size = i + width / 2
      }
    }
  }
  return frames.subarray(0,size)
}

async function* recognize(frames:Int16Array<ArrayBuffer>, language:string, signal:AbortSignal) {
  const result = await fetch('/api/voice/transcribe', {
    method:'POST', body:frames, signal,
    headers:{'content-type':'application/octet-stream','x-fold':'1','x-voice-language':language},
  })
  if (!result.ok || !result.body) {
    const info = await result.json().catch(() => null)
    throw new Error(info?.detail || 'Could not start transcription. Please reopen Voice.')
  }
  const reader = result.body.pipeThrough(new TextDecoderStream()).getReader()
  let pending = ''
  try {
    while (true) {
      const {done,value} = await reader.read()
      if (done) throw new Error('The local connection closed. Please retry.')
      const lines = (pending + value).split('\n')
      pending = lines.pop()!
      for (const line of lines) {
        const part = JSON.parse(line) as Event
        if (part.done) return
        if (part.error) throw new Error(part.error)
        yield part
      }
    }
  } finally {
    await reader.cancel().catch(() => {})
  }
}

export async function transcribe(blob:Blob, language:string, signal:AbortSignal,
  onStatus:(message:string)=>void, onProgress:(seconds:number,total:number)=>void,
  onSegment:(s:Segment)=>void) {
  const audio = await decode(blob)
  signal.throwIfAborted()
  if (audio.duration < 0.5) throw new Error('Record at least a second of speech and try again.')
  if (audio.duration > maxSeconds) throw new Error('Choose a recording up to 90 minutes.')
  onProgress(0,audio.duration)
  let offset = 0
  while (offset < audio.length) {
    signal.throwIfAborted()
    const batch = pcm(audio,offset)
    const start = offset * 1000 / rate
    onStatus('Preparing Whisper')
    for await (const event of recognize(batch,language,signal)) {
      signal.throwIfAborted()
      if (event.status) onStatus(event.status)
      if (event.segment) {
        const s = event.segment
        onSegment({text:s.text,start:s.start+start,end:s.end+start})
        onProgress((s.end + start)/1000,audio.duration)
      }
    }
    offset += batch.length
    onProgress(offset / rate,audio.duration)
  }
}
