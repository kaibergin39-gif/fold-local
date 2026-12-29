import {readFile} from 'node:fs/promises'
import {expect, test} from '@playwright/test'
import {strFromU8, unzipSync} from 'fflate'
import { fromLibrary } from './navigation'

test('reviewed connector results export locally as editable text with references, no active links', async ({page}) => {
  const rows = Array.from({length:42},(_,i) => 'Record ' + i + ' · €540 · Quote sheet row ' + (i + 2))
  const literal = '<a:t>R&D</a:t> =SUM(A1:A5) https://example.invalid/'
  const result = [literal,...rows,'X'.repeat(360),'Final entry'].join('\n')
  await page.route('**/api/connectors/review',route => route.fulfill({json:{
    ticket:'a'.repeat(48), granted:false, call:route.request().postDataJSON().call,
  }}))
  await page.route('**/api/connectors/run',route => route.fulfill({json:{grants:[],activity:[],result}}))

  await page.goto('/')
  const button = (name:string) => page.getByRole('button',{name,exact:true})
  await fromLibrary(page,'Connectors')
  await page.getByLabel('Start date').fill('2027-01-08')
  await page.getByLabel('Weekdays to move').fill('1')
  await button('Review inputs').click()
  await button('Allow once').click()
  await expect(page.locator('.connectorResult')).toContainText('Final entry')
  const requests:string[] = []
  page.on('request',req => {
    if (new URL(req.url()).origin !== new URL(page.url()).origin || req.method() !== 'GET') requests.push(req.url())
  })
  for (const [label,ext] of [['Word','docx'],['PowerPoint','pptx']]) {
    const download = page.waitForEvent('download')
    await button('Download '+label).click()
    const file = await download
    expect(file.suggestedFilename()).toMatch(new RegExp('^Fold .*\\.'+ext+'$'))
    const archive = unzipSync(await readFile(await file.path()))
    const keys = Object.keys(archive)
    expect(keys.some(key => /vbaProject|embeddings\/.+/i.test(key))).toBe(false)
    for (const key of keys.filter(k => k.endsWith('.rels'))) {
      expect(strFromU8(archive[key])).not.toContain('TargetMode="External"')
    }
    const parts = ext==='docx' ? ['word/document.xml'] :
      keys.filter(k => /^ppt\/slides\/slide\d+\.xml$/.test(k)).sort((a,b) => a.localeCompare(b,'en',{numeric:true}))
    if (ext==='pptx') expect(parts.length).toBeGreaterThan(1)
    const content = await page.evaluate(xmls => xmls.map(xml => {
      const doc = new DOMParser().parseFromString(xml,'application/xml')
      if (doc.querySelector('parsererror')) throw new Error('Malformed Office XML')
      return Array.from(doc.getElementsByTagNameNS('*','t'), el => el.textContent).join('')
    }).join(''),parts.map(key => strFromU8(archive[key])))
    expect(content).toContain(literal)
    expect(content).toContain('Final entry')
    expect(content.match(/X/g)).toHaveLength(360)
    for (const row of rows) expect(content).toContain(row)
  }
  expect(requests).toEqual([])
})
