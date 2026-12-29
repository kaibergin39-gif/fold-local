import { expect, test, type Page } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import { decode, encode, templates } from '../src/agentGraph'

const address='https://example.com/products'
const focus='Find the warranty duration'

async function setup(page:Page) {
  const calls:Record<string,unknown>[]=[]
  await page.route('**/api/**', route=>{
    const url=new URL(route.request().url())
    if (url.pathname==='/api/status') return route.fulfill({json:{app:'fold',model:'neutrino-2',state:'ready'}})
    if (url.pathname==='/api/skills') return route.fulfill({json:{skills:[]}})
    if (!['/api/chat','/api/research'].includes(url.pathname)) return route.fulfill({json:{}})
    const body=route.request().postDataJSON()
    calls.push(body)
    const browser=body.web?.browser??body.browser
    const sources=[
      {title:'Products',url:address,excerpt:'Equipment',read:true,browser,pageText:'Equipment'},
      {title:'Warranty',url:'https://example.com/warranty',excerpt:'Two years',read:true,browser:'navigate'},
    ].slice(0,browser==='navigate'?2:1)
    const events=[{sources,usage:{pages:sources.length,searches:body.topic?1:0}},
      {text:browser==='navigate'?'Two years [2].':'Equipment [1].'},{done:true}]
    return route.fulfill({contentType:'application/x-ndjson',body:events.map(event=>JSON.stringify(event)+'\n').join('')})
  })
  await page.goto('/')
  await expect(page.locator('i.ready')).toBeVisible()
  return {calls, button:(name:string)=>page.getByRole('button',{name,exact:true}),
    reader:page.getByLabel('Page reader'),url:page.getByLabel('Web search or HTTPS link')}
}

test('link navigation needs a separate goal and one-time approval, with each source identified',async({page})=>{
  await page.setViewportSize({width:375,height:720})
  const {calls,button,reader,url}=await setup(page)
  await page.getByLabel('Message Fold').fill('Compare against my private notes')
  await button('Web').click()
  await url.fill(address)
  await expect(reader).toHaveValue('static')
  await reader.selectOption('navigate')
  await expect(button('Send message')).toBeDisabled()
  await page.getByLabel('Public goal').fill('https://elsewhere.com/')
  await expect(button('Send message')).toBeDisabled()
  await page.getByLabel('Public goal').fill(focus)
  await expect(button('Send message')).toBeInViewport()
  await button('Send message').click()
  const modal=page.getByRole('dialog',{name:'Review browser access'})
  await expect(modal).toContainText('Up to three pages')
  await expect(modal).toContainText('24 extra same-origin requests')
  await expect(modal).toContainText(address)
  await expect(modal).toContainText(focus)
  await expect(modal).not.toContainText('my private notes')
  await button('Cancel').click()
  await page.getByLabel('Public goal').press('Enter')
  await expect(modal).toBeVisible()
  expect(calls).toEqual([])
  await button('Allow once').click()
  await expect(button('Save reply')).toBeVisible()
  expect(calls[0].web).toEqual({kind:'page',value:address,browser:'navigate',focus})
  await expect(button('Ask this page')).toHaveCount(0)
  await page.locator('.sources summary').click()
  await expect(page.locator('.sources')).toContainText('Agent Browser')
  const download=page.waitForEvent('download')
  await button('Download Markdown').click()
  const md=await readFile(await (await download).path(),'utf8')
  expect(md).toContain('1. <'+address+'> · Agent Browser')
  expect(md).toContain('2. <https://example.com/warranty> · Agent Browser')
  await page.locator('.webInput').click()
  await expect(reader).toHaveValue('static')
  await expect(page.getByLabel('Public goal')).toHaveCount(0)
  await reader.selectOption('render')
  await url.fill('example equipment')
  await expect(reader).toHaveCount(0)
  await url.fill(address)
  await expect(reader).toHaveValue('static')
  await reader.selectOption('render')
  await button('Send message').click()
  await expect(modal).toContainText('One page only')
  await button('Allow once').click()
  await expect(page.locator('.sources')).toHaveCount(2)
  expect(calls[1].web).toEqual({kind:'page',value:address,browser:'render'})
  await page.locator('.sources summary').last().click()
  await expect(page.locator('.sources').last()).toContainText('Playwright')
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(375)
})

test('a failed text read can prefill rendering but cannot approve it',async({page})=>{
  const {calls,button,reader,url}=await setup(page)
  await page.route('**/api/chat',route=>route.fulfill({
    contentType:'application/x-ndjson',body:'{"error":"No readable page text was available."}\n',
  }),{times:1})
  await button('Web').click()
  await url.fill(address)
  await url.press('Enter')
  await button('Review with Playwright').click()
  await expect(url).toHaveValue(address)
  await expect(reader).toHaveValue('render')
  await button('Send message').click()
  await button('Cancel').click()
  expect(calls).toHaveLength(0)
})

test('research browser choices respect page budgets and reset on reapproval',async({page})=>{
  await page.setViewportSize({width:375,height:720})
  const {calls,button,reader}=await setup(page)
  await button('Research topic').click()
  await button('Deep Research').click()
  await page.getByRole('textbox',{name:'Research topic'}).fill('Equipment warranties')
  await button('Quick').click()
  await reader.selectOption('render')
  await button('Decrease page reads').click()
  await expect(reader).toBeDisabled()
  await expect(reader).toHaveValue('static')
  await button('Increase page reads').click()
  await reader.selectOption('navigate')
  await expect(page.getByRole('dialog')).toContainText('Each attempt uses one page read')
  await expect(page.getByRole('dialog')).toContainText('24 extra same-origin requests')
  await expect(button('Approve & start')).toBeInViewport({ratio:1})
  expect(calls).toEqual([])
  await button('Approve & start').click()
  await expect(button('Download report')).toBeVisible()
  expect(calls).toEqual([{topic:'Equipment warranties',approved:true,searches:1,pages:2,mode:'deep',browser:'navigate'}])
  await button('Review budget').click()
  await expect(reader).toHaveValue('static')
  await button('Cancel').click()
  expect(calls).toHaveLength(1)
})

test('a workflow browser step needs separate approval and cannot run in the background',async({page})=>{
  const {calls,button,reader}=await setup(page)
  await button('Agent mode').click()
  await button('Workflow library').click()
  await page.getByRole('button',{name:/Web briefing/}).click()
  await page.getByLabel('Public lookup, Web browsing').click()
  await page.getByLabel('Public HTTPS URL').fill(address)
  await reader.selectOption('navigate')
  await page.getByLabel('Public goal').fill(focus)
  await expect(button('Schedule workflow')).toBeDisabled()
  await button('Run workflow').click()
  await expect(page.locator('.agPermissions')).toContainText(focus)
  await button('Approve and run').click()
  await expect(page.locator('.agPending')).toContainText('Up to three pages')
  await expect(page.locator('.agPending')).toContainText(focus)
  expect(calls).toEqual([])
  await button('Allow once').click()
  await expect(page.getByText('Output ready')).toBeVisible()
  expect(calls[0].web).toEqual({kind:'page',value:address,browser:'navigate',focus})
  await expect(page.locator('.agFields > .agText')).toContainText('Warranty · Agent Browser')
})

test('workflow templates retain settings and reject invalid reader capabilities',()=>{
  const graph=templates().find(template=>template.name==='Web briefing')!.graph
  const lookup=graph.steps[1]
  Object.assign(lookup,{browser:'navigate',focus})
  const tools=['count_weekdays']
  expect(decode(encode(graph),tools).steps[1]).toMatchObject({browser:'navigate',focus})
  lookup.webMode='search'
  expect(()=>decode(encode(graph),tools)).toThrow()
})

test('a Deep Research node uses only the approved topic, limits and selected reader',async({page})=>{
  const {calls,button,reader}=await setup(page)
  await button('Agent mode').click()
  await button('Workflow library').click()
  await page.getByRole('button',{name:/Deep Research report/}).click()
  await page.getByLabel('Input text').fill('Private equipment contract')
  await page.getByLabel('Compare sources, Deep Research').click()
  await page.getByLabel('Public topic').fill('Public warranty comparisons')
  await reader.selectOption('render')
  await expect(button('Schedule workflow')).toBeDisabled()
  await button('Run workflow').click()
  await button('Approve and run').click()
  await expect(page.locator('.agPending')).toContainText('Playwright')
  await expect(page.locator('.agPending')).not.toContainText('Private equipment contract')
  expect(calls).toEqual([])
  await button('Allow once').click()
  await expect(page.getByLabel('Review step output')).toBeVisible()
  expect(calls).toEqual([{topic:'Public warranty comparisons',searches:2,pages:4,mode:'deep',approved:true,browser:'render'}])
})

test('activity search finds browser use without logging the address or goal',async({page})=>{
  const {button,reader,url}=await setup(page)
  await button('Web').click()
  await url.fill(address)
  await reader.selectOption('navigate')
  await page.getByLabel('Public goal').fill(focus)
  await button('Send message').click()
  await button('Allow once').click()
  await expect(button('Save reply')).toBeVisible()
  await button('Activity log').click()
  await page.getByLabel('Search activity').fill('agent browser')
  const dialog=page.getByRole('dialog')
  await expect(dialog).toContainText('Playwright + Agent Browser')
  await expect(dialog).toContainText('2 pages')
  await expect(dialog).not.toContainText(focus)
  await expect(dialog).not.toContainText(address)
})
