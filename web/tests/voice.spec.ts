import { expect, test, type Page } from '@playwright/test'
import { execFileSync } from 'node:child_process'
import { readFile } from 'node:fs/promises'
import { fromLibrary } from './navigation'

// All tests use synthetic audio. None request a physical audio device.
const button = (page:Page,name:string) => page.getByRole('button',{name,exact:true}).first()

async function open(page:Page, mock=true) {
  if (mock) {
    await page.route('**/api/voice/status',route => route.fulfill({json:{installed:true}}))
  }
  await page.goto('/')
  await fromLibrary(page,'Voice')
  await expect(page.getByRole('dialog',{name:'Voice'})).toBeVisible()
}

test('speech capture stops on discard or close and only sends local PCM on explicit transcription', async ({page}) => {
  const calls:Buffer[] = []
  const external:string[] = []
  page.on('request',req=>{
    if (new URL(req.url()).hostname !== '127.0.0.1') external.push(req.url())
  })
  // Replace getUserMedia before the page loads. The recorder consumes
  // a synthetic oscillator stream using the browser's real MediaRecorder.
  await page.addInitScript(()=>{
    Object.defineProperty(navigator.mediaDevices,'getUserMedia',{value:async () => {
      const ctx = new AudioContext()
      const osc = ctx.createOscillator()
      const sink = ctx.createMediaStreamDestination()
      osc.connect(sink)
      osc.start()
      const stream = sink.stream
      const track = stream.getTracks()[0]
      Object.assign(window,{voiceTrack:track})
      return stream
    }})
  })
  await page.route('**/api/voice/transcribe', async route => {
    const req = route.request()
    expect(req.headers()['x-fold']).toBe('1')
    expect(req.headers()['x-voice-language']).toBe('de')
    expect(req.headers()['content-type']).toBe('application/octet-stream')
    calls.push(req.postDataBuffer()!)
    if (calls.length === 1) return route.fulfill({status:503,json:{detail:'Whisper unavailable'}})
    const events = [{segment:{start:0,end:530,text:'Die Besprechung beginnt.'}},{done:true}]
    await route.fulfill({contentType:'application/x-ndjson',body:events.map(e=> JSON.stringify(e)+'\n').join('')})
  })
  const track = () => page.evaluate(() => (window as any).voiceTrack?.readyState)
  await open(page)
  await button(page,'Record').click()
  await button(page,'Discard recording').click()
  await expect.poll(track).toBe('ended')
  await button(page,'Record').click()
  await expect(button(page,'Stop & transcribe')).toBeVisible()
  await button(page,'Close dialog').click()
  await expect.poll(track).toBe('ended')
  expect(calls).toHaveLength(0)
  await fromLibrary(page,'Voice')
  await page.getByLabel('Spoken language').selectOption('de')
  await button(page,'Record').click()
  await expect(page.getByText('00:01',{exact:true})).toBeVisible()
  await button(page,'Stop & transcribe').click()
  await expect(page.getByRole('alert')).toContainText('Whisper unavailable')
  await expect(button(page,'Save recording')).toBeVisible()
  await expect.poll(track).toBe('ended')
  await button(page,'Retry').click()
  const draft = page.getByLabel('Transcript',{exact:true})
  await expect(draft).toHaveValue('Die Besprechung beginnt.')
  await expect.poll(track).toBe('ended')
  await draft.fill('Updated draft\nand private details')
  await draft.press('Meta+ArrowUp')
  await draft.press('Meta+Shift+ArrowRight')
  await expect(button(page,'Insert selection')).toBeVisible()
  await button(page,'Meeting notes').click()
  await expect(page.getByLabel('Message Fold')).toHaveValue(/meeting notes.*Updated draft$/s)
  expect(calls).toHaveLength(2)
  expect(calls[0].length).toBeGreaterThan(16000)
  expect(calls[0].equals(calls[1])).toBe(true)
  expect(external).toEqual([])
})

test('unsupported audio stays in the browser and the dialog fits narrow screens', async ({page}) => {
  const requests:string[] = []
  page.on('request',req=>{ if (req.url().includes('/voice/transcribe')) requests.push(req.url()) })
  await open(page)
  await page.setViewportSize({width:375,height:720})
  const dialog = page.getByRole('dialog',{name:'Voice'})
  await expect(button(page,'Open audio')).toBeInViewport()
  await dialog.getByLabel('Audio file').setInputFiles({
    name:'private-note.mp3', mimeType:'audio/mpeg',buffer:Buffer.from('invalid audio'),
  })
  await expect(dialog.getByRole('alert')).toContainText('could not decode')
  expect(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true)
  expect(requests).toEqual([])
})

test('a long recording crosses a batch boundary and keeps its absolute timestamps', async ({page}) => {
  const requests:number[] = []
  await page.route('**/api/voice/transcribe', async route => {
    requests.push(route.request().postDataBuffer()!.length)
    const segment = {start:0,end:500,text:'Meeting section ' + requests.length}
    await route.fulfill({contentType:'application/x-ndjson',
      body:JSON.stringify({segment})+'\n{"done":true}\n'})
  })
  await open(page)
  // Synthesize a five-minute silent 8 kHz mono WAV in the test browser.
  await page.getByLabel('Audio file').evaluate(input=>{
    const length = 300 * 8000 * 2
    const data = new Uint8Array(44 + length)
    const view = new DataView(data.buffer)
    const tag = (offset:number, s:string) => data.set(new TextEncoder().encode(s),offset)
    tag(0,'RIFF')
    view.setUint32(4,36+length,true)
    tag(8,'WAVEfmt ')
    view.setUint32(16,16,true)
    view.setUint16(20,1,true)
    view.setUint16(22,1,true)
    view.setUint32(24,8000,true)
    view.setUint32(28,16000,true)
    view.setUint16(32,2,true)
    view.setUint16(34,16,true)
    tag(36,'data')
    view.setUint32(40,length,true)
    const transfer = new DataTransfer()
    transfer.items.add(new File([data],'meeting.wav',{type:'audio/wav'}))
    ;(input as HTMLInputElement).files = transfer.files
    input.dispatchEvent(new Event('change',{bubbles:true}))
  })
  await expect(page.getByLabel('Transcript',{exact:true})).toHaveValue('Meeting section 1\nMeeting section 2')
  expect(requests).toHaveLength(2)
  expect(requests[0]).toBeLessThan(300*32000)
  expect(requests[0]+requests[1]).toBe(300*32000)
  const saved = page.waitForEvent('download')
  await button(page,'Original with times').click()
  const text = await readFile(await (await saved).path(),'utf8')
  expect(text).toContain('[04:49] Meeting section 2')
})

test('local Whisper transcribes generated speech and exports timestamps before inserting text', async ({page},info) => {
  test.skip(process.env.FOLD_TEST_VOICE !== '1','Requires Whisper weights and macOS say')
  const file = info.outputPath('speech.wav')
  execFileSync('/usr/bin/say',['-v','Samantha','-o',file,'--file-format=WAVE','--data-format=LEI16@16000',
    'The team meeting starts at ten on Friday. Alex will send the updated budget by Tuesday.'])
  await open(page,false)
  await page.screenshot({path:'../.tools/voice-ready.png'})
  await page.getByLabel('Audio file').setInputFiles(file)
  const draft = page.getByLabel('Transcript',{exact:true})
  await expect(page.getByText('Transcript ready',{exact:true})).toBeVisible({timeout:60_000})
  await expect(draft).toHaveValue(/Friday.*budget.*Tuesday/s)
  await page.screenshot({path:'../.tools/voice-review.png'})
  const saved = page.waitForEvent('download')
  await button(page,'Original with times').click()
  const text = await readFile(await (await saved).path(),'utf8')
  expect(text).toContain('[00:00]')
  expect(text).toContain('Friday')
  await draft.fill('Updated budget by Tuesday.')
  await button(page,'Insert in chat').click()
  await expect(page.getByLabel('Message Fold')).toHaveValue(/Updated budget by Tuesday\./)
})
