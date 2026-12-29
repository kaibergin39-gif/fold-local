import { expect, test, type Page } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import { fromLibrary, recentChats } from './navigation'

const notes = 'Lena will share the agenda on Tuesday.'
const draft = 'Hi team,\nLena will share the agenda on Tuesday.'
const report = draft + '\n\nAgreed actions from the notes\n- Lena · Tuesday\n  ' + notes
const success = [
  {progress:{label:'Meeting analyst', step:1, total:3}},
  {evaluation:{checks:{'No new figures':true, 'Names retained':true}, excerpts:1, omitted:0, revised:false}},
  {text:report, draft}, {done:true},
]

async function setup(page:Page, events:object[]=success) {
  const calls:{url:string; data:object}[] = []
  const unexpected:string[] = []
  page.on('pageerror', error => unexpected.push(error.message))
  await page.route('**/api/status', route => route.fulfill({json:{app:'fold', model:'neutrino-2',state:'ready'}}))
  await page.route('**/api/chat', route => {
    unexpected.push('Unexpected chat request')
    return route.abort()
  })
  await page.route('**/api/workflows/*', route => {
    const req = route.request()
    expect(req.headers()['x-fold']).toBe('1')
    expect(req.method()).toBe('POST')
    calls.push({url:new URL(req.url()).pathname, data:req.postDataJSON()})
    return route.fulfill({contentType:'application/x-ndjson',
      body:events.map(event => JSON.stringify(event) + '\n').join('')})
  })
  await page.goto('/')
  await fromLibrary(page,'Workflows')
  const modal = page.getByRole('dialog',{name:'Workflows'})
  const button = (name:string) => modal.getByRole('button',{name, exact:true})
  const text = modal.getByRole('textbox')
  return {calls, unexpected, modal, button, text}
}

test('verified workflow output downloads with evidence and sends only draft text to the composer', async ({page}) => {
  const {calls, unexpected, modal, button, text} = await setup(page)
  await expect(button('Run workflow')).toBeDisabled()
  await text.fill(notes)
  await button('Run workflow').click()
  await expect(modal.getByLabel('Workflow result')).toHaveText(report)
  await modal.getByText('2 of 2 checks passed').click()
  await expect(modal.getByText('No new figures')).toBeVisible()
  expect(calls).toEqual([{url:'/api/workflows/run', data:{kind:'meeting',text:notes}}])
  const file = page.waitForEvent('download')
  await button('Download').click()
  expect(await readFile(await (await file).path(),'utf8')).toBe(report)
  await button('Use draft in chat').click()
  await expect(modal).toHaveCount(0)
  expect((await page.getByLabel('Message Fold').inputValue()).trim()).toBe(draft)
  expect(unexpected).toEqual([])
})

test('tests use the local fixtures only, even when the editor contains private text', async ({page}) => {
  const {calls, unexpected, modal, button, text} = await setup(page, [
    {case:{name:'Brief', passed:false, detail:'Missing 18%', source:'Example input', draft:'Example draft'}},
    {score:{passed:2, total:3}}, {done:true},
  ])
  await text.fill('Private client material')
  await button('Tests').click()
  await button('Run tests').click()
  await expect(modal.getByText('2 of 3 tests passed')).toBeVisible()
  await modal.getByText(/Missing 18%/).click()
  await expect(modal.getByText('Example input')).toBeVisible()
  const file = page.waitForEvent('download')
  await button('Save results').click()
  const saved = await readFile(await (await file).path(),'utf8')
  expect(saved).toContain('Example draft')
  expect(saved).not.toContain('Private client material')
  expect(calls).toEqual([{url:'/api/workflows/evaluate',data:{}}])
  await button('Meeting').click()
  await expect(text).toHaveValue('Private client material')
  expect(unexpected).toEqual([])
})

test('unsupported drafts are withheld and source text is preserved at mobile width', async ({page}) => {
  const {calls, modal, button, text} = await setup(page, [
    {evaluation:{checks:{'No new figures':false}, excerpts:1, omitted:0, revised:true}},
    {error:'The draft still failed a check after revision.'},
  ])
  await page.setViewportSize({width:375, height:720})
  await button('Edit').click()
  await button('Try example').click()
  const source = await text.inputValue()
  await button('Run workflow').click()
  await expect(modal.getByRole('alert')).toContainText('failed a check')
  await expect(button('Use draft in chat')).toHaveCount(0)
  await expect(text).toHaveValue(source)
  expect(await modal.evaluate(e=>e.scrollWidth<=e.clientWidth)).toBe(true)
  expect(calls).toEqual([{url:'/api/workflows/run',data:{kind:'edit',text:source}}])
})

test('stop aborts the request and a subsequent run uses the selected workflow', async ({page}) => {
  const {calls, button, text, modal} = await setup(page)
  let release!:()=>void
  const pause = new Promise<void>(resolve => { release = resolve })
  await page.route('**/api/workflows/run', async route => {
    await pause
    await route.abort().catch(() => {})
  }, {times:1})
  await button('Brief').click()
  await text.fill(notes)
  const pending = page.waitForRequest('**/api/workflows/run')
  await button('Run workflow').click()
  await pending
  await button('Stop').click()
  await expect(modal.getByRole('alert')).toContainText('Stopped')
  release()
  await expect(text).toHaveValue(notes)
  await button('Run workflow').click()
  await expect(modal.getByLabel('Workflow result')).toHaveText(report)
  expect(calls).toEqual([{url:'/api/workflows/run',data:{kind:'brief',text:notes}}])
})

test('copy and new draft keep the source notes separate and preserve the original',async({page})=>{
  await page.addInitScript(()=>Object.defineProperty(navigator,'clipboard',{value:{
    writeText:async (value:string)=>{document.body.dataset.clip=value},
  }}))
  const {button,unexpected}=await setup(page)
  await button('Close dialog').click()
  const original='Private transcript, do not forward. '+notes
  await page.getByLabel('Message Fold').fill(original)
  await fromLibrary(page,'Workflows')
  await button('Run workflow').click()
  await button('Copy email').click()
  await expect(page.locator('body')).toHaveAttribute('data-clip',draft)
  await button('Use draft in chat').click()
  await expect(page.getByLabel('Message Fold')).toHaveValue(draft)
  const chats=await recentChats(page)
  await chats.getByText('Draft · Original notes',{exact:true}).click()
  await expect(page.getByLabel('Message Fold')).toHaveValue(original)
  expect(unexpected).toEqual([])
})
