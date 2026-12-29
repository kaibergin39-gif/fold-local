import { expect, test, type Page } from '@playwright/test'
import { fromLibrary } from './navigation'

async function open(page:Page) {
  const origin=new URL(test.info().project.use.baseURL!).origin
  const button = (name:string | RegExp) => page.getByRole('button',{name,exact:typeof name === 'string'})
  const operations:string[] = []
  const remote:string[] = []
  page.on('request', request => {
    const url = new URL(request.url())
    if (url.origin !== origin) remote.push(request.url())
    if (request.method() === 'POST') operations.push(url.pathname)
  })
  await page.goto('/')
  await fromLibrary(page,'Connectors')
  await expect(page.getByRole('dialog')).toBeVisible()
  return {button,operations,remote}
}

test('date tool approval runs the real local MCP server, grants and revokes access', async ({page}) => {
  const {button, operations, remote} = await open(page)
  await page.getByLabel('Start date').fill('2027-01-08')
  await page.getByLabel('Weekdays to move').fill('1')
  await button('Review inputs').click()
  await expect(page.getByText('2027-01-08',{exact:true})).toBeVisible()
  expect(operations).not.toContain('/api/connectors/run')
  await page.getByRole('checkbox',{name:/Allow this tool in this tab/}).check()
  await button('Allow in tab and run').click()
  await expect(page.locator('.connectorResult')).toContainText('2027-01-11',{timeout:25_000})
  await button('Back to tools').click()
  await button('Review inputs').click()
  await expect(button('Run tool')).toBeVisible()
  await button('Decline').click()
  await button('Permissions').click()
  await expect(page.getByText('Declined',{exact:true})).toBeVisible()
  await button('Revoke Move a deadline').click()
  await expect(page.getByText('Revoked',{exact:true})).toBeVisible()
  await button('Reset permissions and activity').click()
  await expect(page.getByText('No calls yet.')).toBeVisible()
  await button('Tools').click()
  await button('Review inputs').click()
  await expect(button('Allow once')).toBeVisible()
  expect(remote).toEqual([])
})

test('selected CSV and dates stay local, and a result can become a private draft', async ({page}) => {
  const {button,operations,remote} = await open(page)
  await page.setViewportSize({width:375,height:720})
  await button(/^Profile a CSV/).click()
  await page.getByLabel('Choose a document').setInputFiles({
    name:'Sample.csv',mimeType:'text/csv',buffer:Buffer.from('Product,Sales\nApples,1.10\nPears,2.50'),
  })
  await expect(page.getByText('Sample.csv')).toBeVisible()
  await button('Review inputs').click()
  await page.locator('.connectors summary').click()
  await expect(page.locator('.connectors pre')).toContainText('Pears,2.50')
  expect(await page.locator('dialog').evaluate(el => el.scrollWidth <= el.clientWidth)).toBeTruthy()
  await button('Allow once').click()
  await expect(page.locator('.connectorResult')).toContainText('Sum 3.60',{timeout:25_000})
  await button('Insert into chat').click()
  await expect(page.getByLabel('Message Fold')).toHaveValue(/Sum 3\.60/)
  expect(operations).not.toContain('/api/chat')
  expect(remote).toEqual([])
})

test('a local suggestion only edits the inputs and never approves a call', async ({page}) => {
  await page.route('**/api/connectors/draft',async r => {
    expect(r.request().postDataJSON()).toEqual({text:'Count weekdays in March 2027'})
    return r.fulfill({json:{tool:'count_weekdays',start:'2027-03-01',end:'2027-03-31'}})
  })
  const {button,operations} = await open(page)
  await page.getByLabel('Describe a task').fill('Count weekdays in March 2027')
  await button('Suggest tool').click()
  await expect(page.getByLabel('End date')).toHaveValue('2027-03-31')
  await expect(button(/^Count weekdays/)).toHaveAttribute('aria-pressed','true')
  expect(operations).not.toContain('/api/connectors/review')
  expect(operations).not.toContain('/api/connectors/run')
})
