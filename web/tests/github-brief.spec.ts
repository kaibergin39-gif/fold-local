import {expect, test} from '@playwright/test'
import { fromLibrary } from './navigation'

test('GitHub brief previews exact searches, asks once, and inserts an editable draft', async ({page}) => {
  const button = (name:string) => page.getByRole('button',{name,exact:true})
  const operations:string[] = []
  const query = {repository:'Example/board',end:'2025-03-03',days:7}
  const urls = ['merged','issue'].map(q=>'https://api.github.com/search/issues?q='+q)
  const ticket = 'a'.repeat(48)
  let tab = ''
  // Intercept both local routes. No browser or worker may make a live GitHub request.
  await page.route('https://**', route => {
    operations.push('remote')
    return route.abort()
  })
  await page.route('**/api/connectors/github/**', route=>{
    const post = route.request().postDataJSON()
    const op = new URL(route.request().url()).pathname.split('/').pop()!
    operations.push(op)
    if (op==='review') {
      expect(post).toEqual({tab:expect.stringMatching(/^[a-f0-9]{32}$/),query})
      tab = post.tab
      return route.fulfill({json:{ticket,urls,start:'2025-02-25'}})
    }
    expect(op).toBe('run')
    expect(post).toEqual({tab,query,ticket})
    return route.fulfill({json:{
      merged:{total:1,partial:false,items:[{number:8,title:'Update <b>labels</b>',date:'2025-03-02',action:'merged'}]},
      issues:{total:0,partial:true,items:[]},
    }})
  })
  await page.goto('/')
  await fromLibrary(page,'Connectors')
  await page.setViewportSize({width:375,height:720})
  await button('Apps').click()
  await button('GitHub').click()
  await page.getByLabel('Public repository').fill('Example/board is:private')
  await expect(button('Review GitHub requests')).toBeDisabled()
  await page.getByLabel('Public repository').fill(query.repository)
  await page.getByLabel('End date (UTC)').fill(query.end)
  expect(operations).toEqual([])
  await button('Review GitHub requests').click()
  for (const url of urls) await expect(page.getByText('GET '+url,{exact:true})).toBeVisible()
  expect(operations).toEqual(['review'])
  await button('Cancel').click()
  await button('Review GitHub requests').click()
  await button('Allow two searches').click()
  const result = page.locator('.connectorResult')
  await expect(result).toContainText('https://github.com/Example/board/pull/8')
  await expect(result).toContainText('Partial search')
  await expect(result).toContainText('Update <b>labels</b>')
  expect(await result.locator('b').count()).toBe(0)
  expect(await page.getByRole('dialog').evaluate(el=>el.scrollWidth<=el.clientWidth)).toBeTruthy()
  await button('Insert into chat').click()
  await expect(page.getByLabel('Message Fold')).toHaveValue(/#8 · merged 2025-03-02/)
  expect(operations).toEqual(['review','review','run'])
})
