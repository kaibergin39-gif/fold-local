import { expect, test } from '@playwright/test'

// Run only against an idle local Fold. The worker contacts these public sites.
// The UI itself must keep its traffic on loopback.
test.beforeEach(async({page})=>{
  test.skip(process.env.FOLD_TEST_BROWSER!=='1','Uses public websites and Neutrino-2')
  await page.goto('/')
  await expect(page.locator('i.ready')).toBeVisible({timeout:25_000})
})

test('Playwright renders a JavaScript-only collection and preserves source evidence',async({page})=>{
  test.setTimeout(180_000)
  const address='https://quotes.toscrape.com/js/'
  const button=(name:string)=>page.getByRole('button',{name,exact:true})
  const outbound:string[]=[]
  page.on('request',req=>{if(new URL(req.url()).origin!==new URL(page.url()).origin)outbound.push(req.url())})
  await button('Web').click()
  await page.getByLabel('Web search or HTTPS link').fill(address)
  await page.getByLabel('Page reader').selectOption('render')
  await page.getByLabel('Message Fold').fill('In one sentence, name the author of the first quote on this page.')
  await button('Send message').click()
  await button('Allow once').click()
  await expect(button('Save reply')).toBeVisible({timeout:145_000})
  await expect(page.locator('.markdown')).toContainText('Einstein')
  await expect(page.locator('.markdown .cite').first()).toHaveAttribute('href',address)
  await page.locator('.sources > summary').click()
  await page.getByText('View selected passages',{exact:true}).click()
  await expect(page.locator('.sources')).toContainText('Playwright')
  await expect(page.locator('.sources')).toContainText('Albert Einstein')
  expect(outbound).toEqual([])
})

test('Explore a site finds the tutorial and library in the live Python documentation',async({page})=>{
  test.setTimeout(220_000)
  const button=(name:string)=>page.getByRole('button',{name,exact:true})
  await button('Agent mode').click()
  await button('Workflow library').click()
  await page.getByRole('button',{name:/Explore a site/}).click()
  await button('Run workflow').click()
  await button('Approve and run').click()
  await expect(page.locator('.agPending')).toContainText('https://docs.python.org/3/')
  await button('Allow once').click()
  const draft=page.getByLabel('Review step output')
  await expect(draft).toBeVisible({timeout:180_000})
  const text=await draft.inputValue()
  expect(text).toContain('https://docs.python.org/3/tutorial/index.html')
  expect(text).toContain('https://docs.python.org/3/library/index.html')
  const body=text.split('## Sources')[0]
  expect(body).toMatch(/tutorial/i)
  expect(body).toMatch(/library/i)
  expect(body).toMatch(/\[[23]\]/)
  await button('Approve and continue').click()
  await expect(page.getByText('Output ready')).toBeVisible()
})
