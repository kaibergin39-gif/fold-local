import { expect, test, type Page } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import { fromComposer, fromLibrary } from './navigation'

const origin = 'http://127.0.0.1:8765'
const topic = 'City transport planning'
const file = {name: 'Private notes.txt', text: 'Confidential office figures'}
const report = '## Findings\n\nTransit investment [1, 2]. [Unknown](https://other.example.org/) ' +
  '![Tracking pixel](https://other.example.org/pixel) [9].'
const sources = [
  {title:'Transit plan', url:'https://example.org/plan', excerpt:'Long-term planning.', read:true},
  {title:'Travel survey', url:'https://example.com/survey', excerpt:'A public survey.', read:false},
]

type Job = {topic:string; searches:number; pages:number; approved:boolean}

function stream(events: unknown[]) {
  return {contentType:'application/x-ndjson', body:events.map(event => JSON.stringify(event) + '\n').join('')}
}

async function setup(page: Page, firstRun?: Promise<void>) {
  const unexpected: string[] = []
  const calls: string[] = []
  const jobs: Job[] = []
  const chats: Record<string, unknown>[] = []
  page.on('pageerror', error => unexpected.push(error.message))
  // Only serve the built app from loopback. Intercept every API and deny all other traffic.
  await page.context().route('**/*', async route => {
    const request = route.request()
    const url = new URL(request.url())
    if (url.origin === origin) {
      if (request.method() === 'GET' && !url.pathname.startsWith('/api/')) return route.continue()
      if (url.pathname === '/api/status')
        return route.fulfill({json:{app:'fold', model:'neutrino-2', state:'ready'}})
      calls.push(url.pathname)
      if (url.pathname === '/api/read') return route.fulfill({json:file})
      if (url.pathname === '/api/chat') {
        chats.push(request.postDataJSON())
        return route.fulfill(stream([{text:'Local answer'}, {done:true}]))
      }
      if (url.pathname === '/api/research') {
        if (request.method() !== 'POST' || request.headers()['x-fold'] !== '1' || url.search)
          unexpected.push(request.url())
        const job: Job = request.postDataJSON()
        jobs.push(job)
        if (jobs.length === 1 && firstRun) await firstRun
        const usage = {searches:1, pages:job.pages ? 1 : 0}
        return route.fulfill(stream([
          {progress:{label:'Planning searches', detail:'Working locally from your topic'}},
          {progress:{label:'Search 1 of ' + job.searches, detail:'city transport plans'}, usage:{searches:1, pages:0}},
          {sources:job.pages ? sources : sources.map(s => ({...s, read:false}))},
          {progress:{label:'Comparing sources', detail:'Two results'}, usage},
          {text:report}, {done:true},
        ]))
      }
    }
    unexpected.push(request.url())
    return route.abort()
  })
  await page.goto('/')
  await expect(page.locator('i.ready')).toBeVisible()
  const button = (name:string) => page.getByRole('button', {name, exact:true})
  const dialog = page.getByRole('dialog', {name:'Research'})
  return {
    button, dialog, calls, jobs, chats, unexpected,
    field:dialog.getByRole('textbox', {name:'Research topic'}),
    approve:button('Approve & start'),
    local:page.getByLabel('Message Fold'),
  }
}

test('budget editing, cancel, close and Escape never start a lookup', async ({page}) => {
  const {button, dialog, local, field, approve, calls, unexpected} = await setup(page)
  await local.fill('A private draft')
  await fromComposer(page,'Research topic')
  await expect(field).toHaveValue('')
  await button('Cancel').click()
  await local.evaluate(el=>(el as HTMLTextAreaElement).setSelectionRange(10,15))
  await fromComposer(page,'Research topic')
  await expect(field).toHaveValue('')
  await dialog.getByRole('button',{name:/Use selected text/}).click()
  await expect(field).toHaveValue('draft')
  for (const invalid of ['ab', 'https://example.org/', 'x'.repeat(401)]) {
    await field.fill(invalid)
    await expect(approve).toBeDisabled()
  }
  await field.fill(topic)
  await button('Max').click()
  await expect(button('Increase searches')).toBeDisabled()
  await expect(button('Increase page reads')).toBeDisabled()
  await button('Quick').click()
  await expect(button('Decrease searches')).toBeDisabled()
  await button('Decrease page reads').click({clickCount:2})
  await expect(button('Decrease page reads')).toBeDisabled()
  await expect(dialog).toContainText('using search excerpts only')
  await expect(approve).toBeEnabled()
  await button('Cancel').click()
  await expect(dialog).toHaveCount(0)
  await fromLibrary(page,'Research')
  await expect(field).toHaveValue('')
  await field.fill(topic)
  await field.press('Enter')
  await expect(dialog).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  await fromLibrary(page,'Research')
  await button('Close dialog').click()
  await expect(local).toHaveValue('A private draft')
  expect(calls).toEqual([])
  expect(unexpected).toEqual([])
})

test('one approved topic produces a cited report, preserves the private draft and returns to local chat', async ({page}) => {
  await page.addInitScript(()=>{
    let copied = ''
    Object.defineProperty(navigator,'clipboard',{value:{
      writeText:async (text:string)=>{copied=text},readText:async ()=>copied,
    }})
  })
  const {button, field, local, approve, calls, chats, jobs, unexpected} = await setup(page)
  await local.fill('Private history')
  await local.press('Enter')
  await expect(button('Save reply')).toBeVisible()
  await local.fill('Unsent private draft')
  await page.locator('input[type=file]').setInputFiles({
    name:file.name, mimeType:'text/plain', buffer:Buffer.from(file.text),
  })
  await expect(page.locator('.composer .file')).toContainText(file.name)
  await fromLibrary(page,'Research')
  await expect(field).toHaveValue('')
  await field.fill('  City  transport\nplanning  ')
  await button('Increase searches').click()
  await button('Decrease page reads').click()
  expect(calls).toEqual(['/api/chat', '/api/read'])
  await approve.click()
  await expect(button('Download report')).toBeVisible()
  expect(jobs).toEqual([{topic, searches:3, pages:3, approved:true}])
  await expect(local).toHaveValue('Unsent private draft')
  await expect(page.locator('.composer .file')).toContainText(file.name)
  await expect(page.getByText('Research report', {exact:true})).toBeVisible()
  await expect(page.getByLabel('Budget used')).toHaveText('1 / 3 searches · 1 / 3 page reads')
  await page.locator('.activity summary').click()
  await expect(page.locator('.activity li')).toHaveCount(3)
  await expect(page.locator('.activity')).toContainText('city transport plans')
  await expect(page.getByRole('heading', {name:'Findings'})).toBeVisible()
  await expect(page.locator('.markdown img')).toHaveCount(0)
  await expect(page.locator('.markdown a')).toHaveCount(2)
  await expect(button('Cites 1 page and 1 search excerpt')).toBeVisible()
  await page.locator('.sources summary').click()
  for (const [index, source] of sources.entries()) {
    const citation = page.locator('.markdown a').nth(index)
    await expect(citation).toHaveAttribute('href', source.url)
    await expect(citation).toHaveAttribute('rel', /noreferrer/)
    const row = page.locator('.sources li').nth(index)
    await expect(row.locator('a')).toHaveAttribute('href', source.url)
    await expect(row).toContainText(source.read ? 'Page read' : 'Search excerpt')
  }
  await expect(button('Read in Fold')).toHaveCount(1)
  const downloading = page.waitForEvent('download')
  await button('Download report').click()
  const download = await downloading
  expect(download.suggestedFilename()).toBe('Fold research.md')
  const markdown = await readFile(await download.path(), 'utf8')
  expect(markdown).toContain(topic)
  expect(markdown).toContain('1 of 3 searches · 1 of 3 page reads')
  expect(markdown).toContain('## Findings')
  expect(markdown).toContain('Transit investment [1] [2].')
  expect(markdown).toContain('Cites 1 page and 1 search excerpt')
  expect(markdown).toContain('[1]: <' + sources[0].url + '>')
  expect(markdown).toContain('[2]: <' + sources[1].url + '>')
  expect(markdown).not.toContain('other.example.org')
  expect(markdown).not.toContain('[9]:')
  expect(markdown).toContain('1. <' + sources[0].url + '> · Page read')
  expect(markdown).toContain('2. <' + sources[1].url + '> · Search excerpt')
  expect(markdown).not.toMatch(/private|confidential/i)
  await button('Copy reply').last().click()
  expect(await page.evaluate(()=>navigator.clipboard.readText())).toBe(markdown)
  await expect(button('On device')).toBeVisible()
  await expect(button('Web')).toHaveAttribute('aria-pressed','false')
  await button('Remove attachment').click()
  await local.fill('Summarize locally')
  await local.press('Enter')
  await expect(page.locator('.markdown').last()).toHaveText('Local answer')
  expect(chats[1]).toMatchObject({mode:'chat'})
  expect(chats[1]).not.toHaveProperty('web')
  expect(chats[1]).not.toHaveProperty('research')
  await page.reload()
  await expect(local).toHaveValue('')
  await expect(page.locator('.researchStatus, .sources, .activity')).toHaveCount(0)
  expect(await page.evaluate(() => [localStorage.length, sessionStorage.length])).toEqual([0, 0])
  expect(calls).toEqual(['/api/chat', '/api/read', '/api/research', '/api/chat'])
  expect(unexpected).toEqual([])
})

test('stop aborts the active request and review requires fresh approval', async ({page}) => {
  let release!: () => void
  const pending = new Promise<void>(resolve => { release = resolve })
  const {button, field, approve, jobs, unexpected} = await setup(page, pending)
  await fromComposer(page,'Research topic')
  await field.fill(topic)
  await button('Quick').click()
  await approve.click()
  await expect.poll(() => jobs.length).toBe(1)
  await expect(button('Researching')).toBeVisible()
  const failed = page.waitForEvent('requestfailed', {predicate:r => r.url().endsWith('/api/research'), timeout:5000})
  await button('Stop').click()
  release()
  expect((await failed).failure()?.errorText).toContain('ABORTED')
  await expect(page.getByText('Research incomplete')).toBeVisible()
  await expect(page.getByText(/Research stopped/)).toBeVisible()
  await expect(button('Retry')).toHaveCount(0)
  await button('Review budget').click()
  await expect(field).toHaveValue(topic)
  await expect(button('Quick')).toHaveAttribute('aria-pressed','true')
  await button('Decrease page reads').click({clickCount:2})
  expect(jobs).toEqual([{topic, searches:1, pages:2, approved:true}])
  await approve.click()
  await expect(button('Download report')).toBeVisible()
  expect(jobs[1]).toEqual({topic, searches:1, pages:0, approved:true})
  await expect(page.getByLabel('Budget used').last()).toContainText('Snippets only')
  expect(unexpected).toEqual([])
})

test('narrow screens keep the approval and report controls reachable', async ({page}) => {
  await page.setViewportSize({width:375, height:720})
  const {button, field, approve, dialog, jobs, unexpected} = await setup(page)
  await expect(button('Add files and tools')).toBeInViewport({ratio:1})
  await button('Add files and tools').click()
  await expect(button('Research topic')).toBeInViewport({ratio:1})
  await button('Research topic').click()
  await field.fill(topic)
  await expect(approve).toBeInViewport({ratio:1})
  expect(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true)
  expect(jobs).toEqual([])
  await approve.click()
  await expect(button('Download report')).toBeInViewport({ratio:1})
  await expect(button('Review budget')).toBeInViewport({ratio:1})
  expect(await page.locator('.conversation').evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true)
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(375)
  expect(unexpected).toEqual([])
})

test('a long report opens at the budget and remains there after the composer resizes',async ({page})=>{
  const {button,field,approve}=await setup(page)
  const long=Array.from({length:35},(_,i)=>'Finding '+(i+1)+' about rail services and ticket costs. [1]').join('\n\n')
  await page.route('**/api/research',route=>route.fulfill(stream([
    {progress:{label:'Comparing sources'},usage:{searches:1,pages:1}},
    {sources},{text:long},{done:true},
  ])))
  await fromComposer(page,'Research topic')
  await field.fill(topic)
  await approve.click()
  await expect(button('Download report')).toBeVisible()
  await expect(page.locator('.markdown .cite')).toHaveCount(35)
  await expect(page.locator('.researchStatus')).toBeInViewport()
  await page.setViewportSize({width:750,height:640})
  await expect(page.locator('.researchStatus')).toBeInViewport()
})

test('a report can be navigated and citations checked locally without leaving the claim',async ({page})=>{
  await page.setViewportSize({width:375,height:720})
  const {button,field,approve,unexpected,calls}=await setup(page)
  const long = Array.from({length:12},()=>'- Long-term planning has a dedicated budget. [1]').join('\n')
  const content = '### Key findings\n\n'+long+'\n\n### How the sources compare\n\n'+
    '| Evidence | Scope |\n| --- | --- |\n| Local transit | Public survey [2] |\n\n'+
    '### What remains uncertain\n\n'+long
  await page.route('**/api/research',route=>route.fulfill(stream([
    {progress:{label:'Writing report'},usage:{searches:2,pages:3}},
    {sources:[{...sources[0],writerExcerpt:'Long-term planning.',excerpt:'Long-term planning. '.repeat(130)},
      sources[1],{...sources[1],url:'https://example.net/unused'}]},
    {text:content},{done:true},
  ])))
  await fromComposer(page,'Research topic')
  await field.fill(topic)
  await approve.click()
  await expect(button('Cites 1 page and 1 search excerpt')).toBeVisible()
  await page.getByLabel('Jump to report section').selectOption({label:'How the sources compare'})
  await expect(page.getByRole('heading',{name:'How the sources compare'})).toBeFocused()
  const citation = page.locator('td .cite')
  await expect(citation).toBeInViewport()
  await citation.focus()
  await page.keyboard.press('Enter')
  const preview=page.getByRole('dialog',{name:'Source 2'})
  await expect(preview).toContainText('Public survey [2]')
  await expect(preview).toContainText('only saw a search excerpt')
  await expect(preview).toContainText('A public survey.')
  await expect(preview.getByRole('link')).toHaveAttribute('href',sources[1].url)
  await expect(preview.getByRole('link')).toHaveAttribute('rel',/noreferrer/)
  await page.keyboard.press('Escape')
  await expect(citation).toBeFocused()
  await expect(citation).toBeInViewport()
  await page.locator('.markdown .cite').first().click()
  const pagePreview=page.getByRole('dialog',{name:'Source 1'})
  await expect(pagePreview).toContainText('Page excerpt')
  await expect(pagePreview.getByLabel('Selected text')).toHaveText('Long-term planning.')
  await pagePreview.getByText('Show more context').click()
  await expect(pagePreview.locator('details p')).toBeVisible()
  await expect(button('Close preview')).toBeInViewport()
  expect(await pagePreview.evaluate(el=>el.scrollWidth <= el.clientWidth)).toBe(true)
  await button('Close preview').click()
  await button('Cites 1 page and 1 search excerpt').click()
  await expect(page.locator('.sources > summary')).toBeFocused()
  await expect(page.locator('.sources li').first()).toBeInViewport()
  expect(await page.locator('.conversation').evaluate(el=>el.scrollWidth <= el.clientWidth)).toBe(true)
  expect(calls).toEqual([])
  expect(unexpected).toEqual([])
})

test('evidence notes remain labeled even after a coverage warning',async ({page})=>{
  const {button,field,approve}=await setup(page)
  await page.route('**/api/research',route=>route.fulfill(stream([
    {sources},{text:'### Unresolved comparison\n\nNo data for rail.\n\n## Evidence digest\n\nBus survey [2].'},{done:true},
  ])))
  await fromComposer(page,'Research topic')
  await field.fill(topic)
  await approve.click()
  await expect(page.locator('.researchStatus')).toContainText('Research notes')
  await expect(button('Cites 1 search excerpt')).toBeVisible()
})

test('writing progress and elapsed time remain visible, then the timer stops',async ({page})=>{
  await page.clock.install()
  await page.addInitScript(()=>{
    const fetch = window.fetch
    window.fetch = (input,init)=>{
      if (input !== '/api/research') return fetch(input,init)
      const body = new ReadableStream({
        start(controller) {
          function send(packet:unknown) {
            controller.enqueue(new TextEncoder().encode(JSON.stringify(packet)+'\n'))
          }
          send({progress:{label:'Comparing sources',detail:'Two results'}})
          send({progress:{label:'Writing report',detail:'Checking citations on this Mac'}})
          window.addEventListener('finish-research',()=>{
            send({text:'Summary'})
            send({done:true})
            controller.close()
          },{once:true})
        },
      })
      return Promise.resolve(new Response(body))
    }
  })
  const {button,field,approve,unexpected}=await setup(page)
  await fromComposer(page,'Research topic')
  await field.fill(topic)
  await approve.click()
  await expect(page.locator('.activity summary')).toContainText('Writing report')
  await expect(page.locator('.researchDetail')).toHaveText('Checking citations on this Mac')
  await page.clock.fastForward(67000)
  const timer = page.getByRole('timer',{name:'Research elapsed time'})
  await expect(timer).toHaveText(/^1:\d\d$/)
  await page.evaluate(()=>window.dispatchEvent(new Event('finish-research')))
  await expect(button('Download report')).toBeVisible()
  await expect(page.locator('.researchDetail')).toHaveCount(0)
  const stopped = await timer.innerText()
  await page.clock.fastForward(30000)
  await expect(timer).toHaveText(stopped)
  expect(unexpected).toEqual([])
})

test('Deep Research keeps its own editable budget and sends only the reviewed topic',async ({page})=>{
  await page.setViewportSize({width:375,height:720})
  const {button,dialog,field,local,approve,jobs,calls,unexpected}=await setup(page)
  await local.fill('A private draft for work')
  await fromComposer(page,'Research topic')
  await expect(button('Short report')).toHaveAttribute('aria-pressed','true')
  await button('Quick').click()
  await button('Deep Research').click()
  await expect(dialog).toContainText('several minutes')
  await expect(button('Max')).toHaveAttribute('aria-pressed','true')
  await expect(button('Increase searches')).toBeDisabled()
  await expect(button('Increase page reads')).toBeDisabled()
  await button('Decrease page reads').click()
  await button('Short report').click()
  await expect(button('Quick')).toHaveAttribute('aria-pressed','true')
  await button('Deep Research').click()
  await expect(dialog.getByLabel('Page reads',{exact:true})).toHaveText('7')
  await field.fill(topic)
  await expect(approve).toBeInViewport({ratio:1})
  expect(await dialog.evaluate(el=>el.scrollWidth <= el.clientWidth)).toBe(true)
  expect(calls).toEqual([])
  await approve.click()
  await expect(page.locator('.researchStatus')).toContainText('Deep Research report')
  await expect(local).toHaveValue('A private draft for work')
  expect(jobs).toEqual([{topic,searches:4,pages:7,approved:true,mode:'deep'}])
  await button('Review budget').click()
  await expect(field).toHaveValue(topic)
  await expect(button('Deep Research')).toHaveAttribute('aria-pressed','true')
  await expect(dialog.getByLabel('Page reads',{exact:true})).toHaveText('7')
  await button('Cancel').click()
  expect(calls).toEqual(['/api/research'])
  expect(unexpected).toEqual([])
})

// Hold the same NDJSON connection open across multiple section deliveries.
async function startDeepStream(page:Page) {
  await page.addInitScript(sources=>{
    const fetch = window.fetch
    window.fetch = (input,init)=>{
      if (input !== '/api/research') return fetch(input,init)
      const body = new ReadableStream({
        start(controller) {
          const send = (packet:unknown)=>controller.enqueue(new TextEncoder().encode(JSON.stringify(packet)+'\n'))
          init?.signal?.addEventListener('abort',()=>controller.error(init.signal?.reason))
          send({sources,usage:{searches:2,pages:3}})
          send({progress:{label:'Writing section 1 of 3',detail:'Executive summary'}})
          send({text:'### Executive summary\n\n'+'Planners collected transport data. '.repeat(14)+'[1]'})
          send({progress:{label:'Writing section 2 of 3',detail:'Public feedback'}})
          window.addEventListener('next-section',()=>{
            send({text:'\n\n### Public feedback\n\n'+'Riders completed a public survey. [2]\n\n'.repeat(30)})
            send({progress:{label:'Writing section 3 of 3',detail:'Service planning'}})
          },{once:true})
          window.addEventListener('finish-research',()=>{
            send({text:'### Service planning\n\nUse the transport data and survey together. [1] [2]'})
            send({done:true})
            controller.close()
          },{once:true})
        },
      })
      return Promise.resolve(new Response(body))
    }
  },[{...sources[0],excerpt:'Long-term planning. '.repeat(400)},sources[1]])
  const app = await setup(page)
  await fromComposer(page,'Research topic')
  await app.button('Deep Research').click()
  await app.field.fill(topic)
  await app.approve.click()
  await expect(page.locator('.activity summary')).toContainText('Writing section 2 of 3')
  await expect(page.getByRole('heading',{name:'Executive summary'})).toBeVisible()
  await expect(app.button('Download report')).toHaveCount(0)
  await expect(app.button('Save chat to a project')).toHaveCount(0)
  return app
}

test('Deep Research streams sections without closing previews or losing navigation',async ({page})=>{
  await page.setViewportSize({width:375,height:720})
  const {button,unexpected}=await startDeepStream(page)
  const citation = page.locator('.markdown .cite').first()
  await citation.click()
  const preview=page.getByRole('dialog',{name:'Source 1'})
  await expect(preview.locator('.citedClaim')).toContainText('Planners collected transport data.')
  await expect(preview.getByLabel('Selected text')).toContainText('Long-term planning.')
  await expect(button('Close preview')).toBeInViewport()
  await page.evaluate(()=>window.dispatchEvent(new Event('next-section')))
  await expect(page.locator('.activity summary')).toContainText('Writing section 3 of 3')
  await expect(preview).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(citation).toBeFocused()
  const jump=page.getByLabel('Jump to report section')
  await jump.selectOption({label:'Public feedback'})
  const heading=page.getByRole('heading',{name:'Public feedback'})
  await expect(heading).toBeInViewport()
  await expect(heading).toBeFocused()
  await page.evaluate(()=>window.dispatchEvent(new Event('finish-research')))
  await expect(button('Download report')).toBeVisible()
  await expect(button('Save chat to a project')).toBeVisible()
  await expect(heading).toBeInViewport()
  await jump.selectOption({label:'Service planning'})
  await expect(page.getByRole('heading',{name:'Service planning'})).toBeInViewport()
  await expect(jump).toBeInViewport()
  await jump.selectOption({label:'Report start'})
  await expect(page.locator('.researchStatus')).toBeInViewport()
  const downloading=page.waitForEvent('download')
  await button('Download report').click()
  const result=await downloading
  expect(result.suggestedFilename()).toBe('Fold Deep Research.md')
  const md = await readFile(await result.path(),'utf8')
  expect(md).toMatch(/^# Fold Deep Research\n/)
  expect(md).toMatch(/Executive summary[^]*Public feedback[^]*Service planning/)
  expect(md).toContain('[1]: <'+sources[0].url+'>')
  expect(md).toContain('[2]: <'+sources[1].url+'>')
  expect(unexpected).toEqual([])
})

test('stopping Deep Research keeps checked sections and clearly labels partial exports',async ({page})=>{
  const {button,unexpected}=await startDeepStream(page)
  await button('Stop').click()
  await expect(page.locator('.researchStatus')).toContainText('Deep Research incomplete')
  await expect(button('Save chat to a project')).toHaveCount(0)
  await expect(button('Download report')).toHaveCount(0)
  const downloading=page.waitForEvent('download')
  await button('Download partial report').click()
  const md = await readFile(await (await downloading).path(),'utf8')
  expect(md).toContain('# Fold Deep Research · Incomplete')
  expect(md).toContain('### Executive summary')
  expect(md).not.toContain('Public feedback')
  expect(md).toContain('[1]: <'+sources[0].url+'>')
  await button('Review budget').click()
  await expect(button('Deep Research')).toHaveAttribute('aria-pressed','true')
  expect(unexpected).toEqual([])
})

test('Deep Research distinguishes limited evidence and a lost connection from a full report',async ({page})=>{
  const {button,field,approve,unexpected}=await setup(page)
  const section='### Executive summary\n\nPlanners collected transport data. [1]'
  let disconnected = false
  await page.route('**/api/research',route=>route.fulfill(stream([
    {sources},{text:section},
    ...disconnected ? [] : [{text:'\n\n### Research limits\n\nThere was too little page text.'},{done:true}],
  ])))
  await fromComposer(page,'Research topic')
  await button('Deep Research').click()
  await field.fill(topic)
  await approve.click()
  await expect(button('Download partial report')).toBeVisible()
  await expect(page.locator('.researchStatus')).toContainText('Deep Research incomplete')
  await expect(page.getByRole('heading',{name:'Research limits'})).toBeVisible()
  disconnected=true
  await button('Review budget').click()
  await approve.click()
  await expect(page.getByText('The local connection closed. Please retry.')).toBeVisible()
  await expect(button('Download partial report')).toHaveCount(2)
  await expect(button('Download report')).toHaveCount(0)
  await expect(page.locator('.markdown .cite')).toHaveCount(2)
  expect(unexpected).toEqual([])
})
