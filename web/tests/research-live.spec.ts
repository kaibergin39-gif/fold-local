import { expect, test } from '@playwright/test'
import { readFile } from 'node:fs/promises'

test('local Neutrino researches a public comparison and exports its sources', async ({page}) => {
  test.skip(process.env.FOLD_TEST_RESEARCH !== '1', 'Uses the real model and public internet')
  test.setTimeout(360_000)
  const topic = 'How do MLX and Core ML compare for on-device machine learning on Apple silicon?'
  const button = (name:string) => page.getByRole('button', {name,exact:true})
  const remote: string[] = []
  page.on('request', req => {
    if (!req.url().startsWith('http://127.0.0.1:8765/')) remote.push(req.url())
  })
  await page.goto('/')
  await button('Research').click()
  await page.getByRole('textbox',{name:'Research topic'}).fill(topic)
  await button('Decrease page reads').click()
  await expect(button('Approve & start')).toBeEnabled()
  await page.screenshot({path:'../.tools/research-approval.png'})
  await button('Approve & start').click()
  await expect(page.locator('.researchStatus')).toContainText('Researching')
  await page.locator('.activity summary').click()
  await expect(page.locator('.activity')).toContainText('Comparing sources',{timeout:240_000})
  console.log(await page.locator('.activity ol').innerText())
  await page.screenshot({path:'../.tools/researching.png'})
  await page.locator('.activity summary').click()
  await expect(button('Download report')).toBeVisible({timeout:180_000})
  await expect(page.locator('.markdown .cite').first()).toBeVisible()
  await expect(page.locator('.researchStatus')).toBeInViewport()
  await page.screenshot({path:'../.tools/research-report.png'})
  const result = page.waitForEvent('download')
  await button('Download report').click()
  const file = await result
  await file.saveAs('../.tools/research-report.md')
  const md = await readFile(await file.path(), 'utf8')
  expect(md).toContain(topic)
  expect(md).toMatch(/[12] of 2 searches · [0-3] of 3 page reads/)
  expect(md).toContain('### How the sources compare')
  expect(md).toContain('### What remains uncertain')
  const links = await page.locator('.sources a').evaluateAll(all => all.map(a => a.getAttribute('href')))
  expect(links.length).toBeGreaterThanOrEqual(2)
  const cited = new Set([...md.matchAll(/\[(\d+)\]/g)].map(m=>Number(m[1])))
  expect(cited.size).toBeGreaterThanOrEqual(2)
  for (const id of cited) {
    expect(links[id-1]).toMatch(/^https:\/\//)
    expect(md).toContain(id + '. <' + links[id-1] + '>')
  }
  expect(remote).toEqual([])
})
