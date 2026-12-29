import {expect, test} from '@playwright/test'
import {execFileSync} from 'node:child_process'
import {readFile} from 'node:fs/promises'
import { fromLibrary } from './navigation'

// The browser uses a generated file. No microphone, external request or user vault.
test('recording to checked follow-up on Whisper and Neutrino',async ({page},info)=>{
  test.skip(process.env.FOLD_TEST_MEETING!=='1','Requires local speech recognition and Neutrino')
  test.setTimeout(360000)
  const file=info.outputPath('speech.wav')
  execFileSync('/usr/bin/say',['-v','Samantha','-o',file,'--file-format=WAVE','--data-format=LEI16@16000',
    'The team meeting starts at ten on Friday. Alex will send the updated budget by Tuesday.'])
  const requests:string[]=[]
  page.on('request',req=>{
    const url=new URL(req.url())
    if (url.origin!=='http://127.0.0.1:8765' || req.method()==='POST')requests.push(url.origin+url.pathname)
  })
  const button=(name:string)=>page.getByRole('button',{name,exact:true})
  await page.goto('/')
  await fromLibrary(page,'Voice')
  await page.getByLabel('Audio file').setInputFiles(file)
  await expect(page.getByText('Transcript ready',{exact:true})).toBeVisible({timeout:60000})
  const transcript=await page.getByLabel('Transcript',{exact:true}).inputValue()
  expect(transcript).toMatch(/Alex.*budget.*Tuesday/s)
  await button('Insert in chat').click()
  await fromLibrary(page,'Workflows')
  await expect(page.getByRole('dialog').getByRole('textbox')).toHaveValue(transcript.trim())
  await button('Run workflow').click()
  await expect(page.getByRole('dialog').getByText(/analyst/i).first()).toBeVisible({timeout:20000})
  await page.screenshot({path:'../.tools/meeting-analysis.png'})
  const result=page.getByLabel('Workflow result')
  await expect(result).toBeVisible({timeout:260000})
  const content=await result.innerText()
  console.log(content)
  expect(content.split('Agreed actions')[0]).toMatch(/Alex.*budget.*Tuesday/s)
  await page.screenshot({path:'../.tools/meeting-result.png'})
  const downloaded=page.waitForEvent('download')
  await button('Download').click()
  expect(await readFile(await (await downloaded).path(),'utf8')).toContain('Tuesday')
  expect(requests).toEqual(['http://127.0.0.1:8765/api/voice/transcribe','http://127.0.0.1:8765/api/workflows/run'])
})
