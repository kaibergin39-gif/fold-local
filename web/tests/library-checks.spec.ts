import {expect, test} from '@playwright/test'
import { fromLibrary } from './navigation'

const record={title:'Synthetic library record',year:'2025',venue:'Journal',authors:'Example',key:'ABCD1234',
  doi:'10.1234/EXAMPLE',updates:false}

test('library search and Crossref review are separate, explicit actions',async ({page})=>{
  const calls:string[]=[]
  const remote:string[]=[]
  page.on('request',req=>{
    if(new URL(req.url()).origin!==new URL(page.url()).origin && !req.isNavigationRequest()) remote.push(req.url())
  })
  // No real Zotero library, external provider or credentials are used here.
  await page.route('**/api/connectors/research/**',r=>{
    const action=new URL(r.request().url()).pathname.split('/').at(-1)!
    calls.push(action)
    const body=r.request().postDataJSON()
    if(action==='zotero'){
      expect(body).toEqual({query:'Synthetic library'})
      return r.fulfill({json:{items:[record]}})
    }
    const tab=expect.stringMatching(/^[0-9a-f]{32}$/)
    const ticket='a'.repeat(48)
    if(action==='review'){
      expect(body).toEqual({tab,dois:[record.doi]})
      return r.fulfill({json:{ticket,urls:['https://api.crossref.org/works/10.1234/EXAMPLE']}})
    }
    if(action==='crossref'){
      expect(body).toEqual({tab,ticket,dois:[record.doi]})
      return r.fulfill({json:{records:[{status:'ok',doi:record.doi,item:{...record,key:'',year:'2026'}}]}})
    }
    return r.abort()
  })
  await page.goto('/')
  const button=(name:string)=>page.getByRole('button',{name,exact:true})
  await fromLibrary(page,'Connectors')
  await button('Apps').click()
  await button('Research library').click()
  await page.getByLabel('Zotero search').fill('Synthetic library')
  expect(calls).toEqual([])
  await button('Search Zotero').click()
  await page.getByRole('checkbox',{name:/Synthetic library record/}).check()
  expect(calls).toEqual(['zotero'])
  await page.getByLabel('DOIs to check').fill('not a DOI')
  await button('Review DOIs').click()
  await expect(page.getByText(/up to five valid DOIs/)).toBeVisible()
  expect(calls).toEqual(['zotero'])
  await page.getByLabel('DOIs to check').fill('https://doi.org/10.1234/example')
  await page.setViewportSize({width:375,height:720})
  await button('Review DOIs').click()
  await expect(page.getByText('https://api.crossref.org/works/10.1234/EXAMPLE')).toBeVisible()
  expect(calls).toEqual(['zotero','review'])
  expect(await page.locator('dialog').first().evaluate(el=>el.scrollWidth<=el.clientWidth)).toBeTruthy()
  await button('Back').click()
  await button('Review DOIs').click()
  await button('Allow once').click()
  await expect(page.locator('.connectorResult')).toContainText('Year differs · Library 2025 · Crossref 2026')
  await button('Insert into chat').click()
  await expect(page.getByLabel('Message Fold')).toHaveValue(/Metadata can identify a paper/)
  expect(calls).toEqual(['zotero','review','review','crossref'])
  expect(remote).toEqual([])
})
