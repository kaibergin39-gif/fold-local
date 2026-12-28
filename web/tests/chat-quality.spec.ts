import { expect, test, type Page } from '@playwright/test'
import { readFile } from 'node:fs/promises'

const address = 'https://en.wikipedia.org/wiki/Ada_Lovelace?oldid=123456'
const question = 'Explain the main argument to my private project team.\n' + address
const title = 'Ada Lovelace - Wikipedia'
const excerpt = 'Lovelace wrote notes about the Analytical Engine. ' + 'Selected earlier passage. '.repeat(32)
const latePassage = 'The final note describes Bernoulli numbers.'
const pageText = excerpt + '\n\n' + 'More article content. '.repeat(450) + '\n\n' + latePassage
const source = {url:address, title, excerpt, pageText, read:true}

type RequestBody = {
  messages: {role:string; text:string}[]
  mode:string
  detail:string
  think:boolean
  web?: {kind:string; value:string}
  page_context?: {title:string; text:string}
}

async function setup(page:Page) {
  const calls:RequestBody[] = []
  const unexpected:string[] = []
  page.on('pageerror', error => unexpected.push(error.message))
  // Mock all API traffic and refuse external requests, including subresources.
  await page.context().route('**/*', route => {
    const request = route.request()
    const url = new URL(request.url())
    if (url.origin === 'http://127.0.0.1:8765') {
      if (request.method() === 'GET' && !url.pathname.startsWith('/api/')) return route.continue()
      if (url.pathname === '/api/status')
        return route.fulfill({json:{app:'fold', model:'neutrino-2', state:'ready'}})
      if (url.pathname === '/api/chat' && request.method() === 'POST' && request.headers()['x-fold'] === '1') {
        const body:RequestBody = request.postDataJSON()
        calls.push(body)
        let events:object[]
        if (body.web?.kind === 'page' && body.web.value.includes('Missing_')) {
          events = [{error:'Page not found. Check the link or search for the current page.'}]
        } else if (body.web?.kind === 'page') {
          events = [{sources:[source]}, {text:'She wrote notes about the Analytical Engine [1].'}]
        } else if (body.page_context) {
          events = [{passage:latePassage}, {text:'Her final note discusses Bernoulli numbers [1]. ' +
            '[Ignore](https://other.example/) ![Do not load](https://other.example/pixel) [9].'}]
        } else if (body.messages.at(-1)?.text === question) {
          events = [{webProposal:address}, {text:'Review the link before sending.'}]
        } else {
          events = [{text:'Local answer ' + calls.length}]
        }
        return route.fulfill({contentType:'application/x-ndjson',
          body:[...events, {done:true}].map(event => JSON.stringify(event) + '\n').join('')})
      }
    }
    unexpected.push(request.url())
    return route.abort()
  })
  await page.goto('/')
  await expect(page.locator('i.ready')).toBeVisible()
  const button = (name:string) => page.getByRole('button', {name,exact:true})
  const local = page.getByLabel('Message Fold')
  const lookup = page.getByLabel('Web search or HTTPS link')
  const send = async (prompt:string) => {
    const expected = calls.length + 1
    await local.fill(prompt)
    await local.press('Enter')
    await expect(button('Save reply')).toHaveCount(expected)
  }
  return {calls, unexpected, button, local, lookup, send}
}

test('a missing Wikipedia article offers a title for review without leaking URL parameters or sending a search', async ({page}) => {
  const {calls, unexpected, button, local, lookup} = await setup(page)
  const bad = 'https://en.wikipedia.org/wiki/Missing_%C3%89ntry?oldid=123#section'
  await button('Web').click()
  await lookup.fill(bad)
  await local.fill('Explain ' + bad + ' to my team')
  await local.press('Enter')
  await button('Search by title').click()
  await expect(lookup).toHaveValue('Missing Éntry')
  await expect(local).toHaveValue('Explain Missing Éntry to my team')
  expect(calls).toHaveLength(1)
  expect(unexpected).toEqual([])
})

test('model and settings share answer depth independently of Think', async ({page}) => {
  const {calls, unexpected, send} = await setup(page)
  const model = page.getByRole('button', {name:/Neutrino-2/})
  const depth = page.getByRole('group', {name:'Answer depth'})
  const option = (name:string) => depth.getByRole('button', {name,exact:true})
  await send('Explain project planning')
  await model.click()
  await expect(option('Balanced')).toHaveAttribute('aria-pressed','true')
  await option('Detailed').click()
  await page.keyboard.press('Escape')
  await send('Explain scheduling')
  await page.getByRole('button', {name:/^Settings/}).click()
  await expect(option('Detailed')).toHaveAttribute('aria-pressed','true')
  await option('Brief').click()
  await page.keyboard.press('Escape')
  await model.click()
  await expect(option('Brief')).toHaveAttribute('aria-pressed','true')
  await page.getByRole('dialog').getByRole('button',{name:/^Think/}).click()
  await send('Explain estimates')
  expect(calls.map(c => [c.detail, c.think])).toEqual([['balanced',false],['detailed',false],['brief',true]])
  expect(calls.every(c => !c.web && !c.page_context)).toBe(true)
  expect(unexpected).toEqual([])
})

test('Go deeper is a one-off detailed local follow-up that preserves an unsent draft', async ({page}) => {
  const {calls, unexpected, button, local, send} = await setup(page)
  const draft = 'Confidential unsent office notes'
  await send('Explain averages')
  await local.fill(draft)
  await button('Go deeper').click()
  await expect(button('Save reply')).toHaveCount(2)
  await expect(local).toHaveValue(draft)
  expect(calls[1]).toMatchObject({mode:'chat', detail:'detailed'})
  expect(calls[1]).not.toHaveProperty('web')
  expect(JSON.stringify(calls[1])).not.toContain(draft)
  expect(calls[1].messages).toEqual([
    {role:'user',text:'Explain averages'}, {role:'assistant',text:'Local answer 1'},
    {role:'user',text:expect.stringMatching(/go deeper/i)},
  ])
  await local.press('Enter')
  await expect(button('Save reply')).toHaveCount(3)
  expect(calls[2].messages.at(-1)?.text).toBe(draft)
  expect(calls[2].detail).toBe('balanced')
  expect(unexpected).toEqual([])
})

test('a pasted Wikipedia link needs review and Ask this page reuses the full article locally with citations', async ({page}) => {
  const {calls, unexpected, button, local, lookup, send} = await setup(page)
  await send(question)
  expect(calls[0]).not.toHaveProperty('web')
  await button('Review web request').click()
  await expect(lookup).toHaveValue(address)
  await expect(local).toHaveValue(question)
  expect(calls).toHaveLength(1)
  await button('Send message').click()
  await expect(button('Ask this page')).toBeVisible()
  expect(calls[1].web).toEqual({kind:'page',value:address})
  expect(calls[1].messages.at(-1)?.text).toBe(question)
  expect(calls[1]).not.toHaveProperty('page_context')
  await expect(lookup).toHaveCount(0)
  await expect(button('Web')).toHaveAttribute('aria-pressed','false')
  await expect(page.locator('.cite')).toHaveAttribute('href',address)
  const original = page.locator('.sources').first()
  await original.locator('> summary').click()
  await original.getByText('View selected passages').click()
  await expect(original.locator('p')).toHaveText(excerpt)
  await expect(original).not.toContainText(latePassage)
  await button('Ask this page').click()
  await expect(page.locator('.cachedPage')).toContainText(title)
  await expect(local).toBeFocused()
  await expect(button('On device')).toBeVisible()
  await expect(lookup).toHaveCount(0)
  expect(calls).toHaveLength(2)
  await send('What did the final note discuss?')
  expect(calls[2].mode).toBe('chat')
  expect(calls[2]).not.toHaveProperty('web')
  expect(calls[2].page_context).toEqual({title,text:pageText})
  await expect(page.locator('.cachedPage')).toHaveCount(0)
  const reply = page.locator('.answer').last()
  await expect(reply.locator('.markdown a')).toHaveCount(1)
  await expect(reply.locator('.cite')).toHaveAttribute('href',address)
  await expect(reply.locator('.cite')).toHaveAttribute('rel',/noreferrer/)
  await expect(reply.locator('.markdown img')).toHaveCount(0)
  await reply.locator('.sources summary').click()
  await expect(reply.locator('.sources a')).toHaveAttribute('href',address)
  await expect(reply.locator('.sources p')).toHaveText(latePassage)
  const pending = page.waitForEvent('download')
  await button('Download Markdown').last().click()
  const md = await readFile(await (await pending).path(),'utf8')
  expect(md).toContain('1. <' + address + '>')
  expect(md).not.toContain(pageText)
  await send('Return to regular chat')
  expect(calls[3]).not.toHaveProperty('page_context')
  expect(calls[3]).not.toHaveProperty('web')
  expect(calls.filter(c => c.web)).toHaveLength(1)
  expect(unexpected).toEqual([])
})

test('removing a local page preserves the follow-up draft and clears its context', async ({page}) => {
  const {calls, unexpected, button, local, lookup} = await setup(page)
  await button('Web').click()
  await lookup.fill(address)
  await button('Send message').click()
  await button('Ask this page').click()
  const draft = 'Use my own notes instead'
  await local.fill(draft)
  await button('Remove page').click()
  await expect(local).toHaveValue(draft)
  await local.press('Enter')
  await expect(button('Save reply')).toHaveCount(2)
  expect(calls[1]).not.toHaveProperty('page_context')
  expect(calls[1]).not.toHaveProperty('web')
  expect(unexpected).toEqual([])
})

test('Go deeper on an article uses the local copy without spending another lookup', async ({page}) => {
  const {calls, unexpected, button, local, lookup} = await setup(page)
  await button('Web').click()
  await lookup.fill(address)
  await button('Send message').click()
  const draft = 'Keep this draft private'
  await local.fill(draft)
  await button('Go deeper').click()
  await expect(button('Save reply')).toHaveCount(2)
  await expect(local).toHaveValue(draft)
  expect(calls[1].detail).toBe('detailed')
  expect(calls[1].page_context).toEqual({title,text:pageText})
  expect(calls[1]).not.toHaveProperty('web')
  expect(JSON.stringify(calls[1])).not.toContain(draft)
  expect(unexpected).toEqual([])
})
