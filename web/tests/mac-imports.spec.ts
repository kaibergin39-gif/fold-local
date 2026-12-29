import { test, expect, type Page } from '@playwright/test'

// All EventKit requests terminate at Playwright. No valid import ticket is ever created.
async function open(page:Page) {
  const calls:string[] = []
  await page.route('**/api/connectors/mac/**', async route=>{
    const action = new URL(route.request().url()).pathname.split('/').pop()
    const data = route.request().postDataJSON()
    if (action==='review') {
      calls.push('review')
      return route.fulfill({json:{ticket:'synthetic-invalid-ticket'}})
    }
    if (action==='run' && data.ticket==='synthetic-invalid-ticket') {
      calls.push(data.decision)
      return route.fulfill({json:data.decision==='deny' ? {} : {text:'Mock calendar · 10:00–10:30'}})
    }
    return route.abort()
  })
  const button = (name:string)=>page.getByRole('button',{name,exact:true})
  await page.goto('/')
  if (await button('Open sidebar').isVisible()) await button('Open sidebar').click()
  await page.getByRole('button',{name:/^Connectors/}).first().click()
  await button('Apps').click()
  await page.getByRole('button',{name:/^Mac apps/i}).click()
  return {button,calls}
}

test('simulated macOS review requires explicit permission on every import',async({page})=>{
  const {button,calls}=await open(page)
  await expect(button('Review Mac access')).toBeDisabled()
  await page.getByLabel('Calendar name').fill('Mock calendar')
  await button('Review Mac access').click()
  await expect(button('Read once')).toBeDisabled()
  expect(calls).toEqual(['review'])
  await button('Decline').click()
  await expect(button('Review Mac access')).toBeVisible()
  expect(calls).toEqual(['review','deny'])
  await button('Review Mac access').click()
  await page.getByRole('checkbox',{name:/understand the full macOS/}).check()
  await button('Read once').click()
  await expect(page.locator('.macImports pre')).toContainText('10:00–10:30')
  expect(calls).toEqual(['review','deny','review','once'])
  await button('Insert into chat').click()
  await expect(page.getByLabel('Message Fold')).toHaveValue(/Mock calendar/)
})

test('note export preview stays separate from OS access on mobile',async({page})=>{
  await page.setViewportSize({width:375,height:720})
  const {button,calls}=await open(page)
  await page.getByRole('button',{name:/^Notes/}).click()
  await page.getByLabel('Choose a note export').setInputFiles({
    name:'Example.md',mimeType:'text/markdown',buffer:Buffer.from('Sample item'),
  })
  await button('Preview export').click()
  await expect(page.locator('.macImports pre')).toContainText('Sample item')
  await button('Discard').click()
  expect(calls).toEqual([])
})
