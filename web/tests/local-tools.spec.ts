import {expect, test, type Page} from '@playwright/test'
import {strToU8, zipSync} from 'fflate'
import { fromComposer } from './navigation'

function workbook(name:string, amount:number) {
  const values=[['Item','Cost'],['Desks',3200],['Chairs',amount],['Delivery',amount===1400?200:480]]
  const rows=values.map((row,i)=>'<row r="'+(i+1)+'">'+row.map((v,j)=>{
    const ref=' r="'+(j?'B':'A')+(i+1)+'"'
    return typeof v==='number'?'<c'+ref+'><v>'+v+'</v></c>':'<c'+ref+' t="inlineStr"><is><t>'+v+'</t></is></c>'
  }).join('')+'</row>').join('')
  const sheet=strToU8('<worksheet><sheetData>'+rows+'</sheetData></worksheet>')
  const data=zipSync({
    'xl/workbook.xml':strToU8('<workbook xmlns:r="urn:rels"><sheets><sheet name="First" r:id="r1"/><sheet name="Quote" r:id="r2"/></sheets></workbook>'),
    'xl/_rels/workbook.xml.rels':strToU8('<Relationships><Relationship Id="r1" Type="x/worksheet" Target="worksheets/s1.xml"/><Relationship Id="r2" Type="x/worksheet" Target="worksheets/s2.xml"/></Relationships>'),
    'xl/worksheets/s1.xml':sheet,'xl/worksheets/s2.xml':sheet,
  })
  return {name,mimeType:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',buffer:Buffer.from(data)}
}
function actions(page:Page) {
  const button=(name:string)=>page.getByRole('button',{name,exact:true})
  const prompt=page.getByLabel('Message Fold')
  const ask=async(text:string)=>{await prompt.fill(text);await button('Send message').click()}
  const posts:string[]=[]
  page.on('request',req=>{if(req.method()==='POST')posts.push(new URL(req.url()).pathname)})
  return {button,ask,posts}
}
test('submitted spreadsheet question, sheet choices and one-shot approval return an exact result in chat',async ({page})=>{
  const {button,ask,posts}=actions(page)
  await page.goto('/')
  await ask('Compare two Excel quotes')
  await page.getByLabel('Original workbook',{exact:true}).setInputFiles(workbook('March.xlsx',1400))
  await page.getByLabel('Original workbook sheet').selectOption('Quote')
  await expect(page.getByLabel('Original workbook sheet')).toHaveValue('Quote')
  await page.getByLabel('Revised workbook',{exact:true}).setInputFiles(workbook('April.xlsx',1660))
  await page.getByLabel('Revised workbook sheet').selectOption('Quote')
  await expect(page.getByLabel('Revised workbook sheet')).toHaveValue('Quote')
  await page.getByLabel('Match rows by').selectOption('Item')
  await page.getByLabel('Amount column').selectOption('Cost')
  await button('Review inputs').click()
  const modal=page.getByRole('dialog')
  await expect(modal.getByText('March.xlsx',{exact:true})).toBeVisible()
  await expect(modal.getByText('April.xlsx',{exact:true})).toBeVisible()
  expect(posts).not.toContain('/api/connectors/run')
  await button('Allow once').click()
  await expect(page.locator('.chatToolResult')).toContainText('Net change +540 (+11.25%)')
  await expect(page.locator('.chatToolResult')).toContainText('Delivery · B4 200 → B4 480 · +280')
  expect(posts).not.toContain('/api/chat')
  expect(posts.filter(x=>x.endsWith('/run'))).toHaveLength(1)
  await page.route('**/api/chat',r=>{
    const body=r.request().postDataJSON()
    expect(body.messages[0].text).toContain('Net change +540')
    expect(JSON.stringify(body)).not.toContain('Desks,3200')
    return r.fulfill({body:'{"text":"OK"}\n'})
  })
  await ask('Explain the increase')
  await expect.poll(()=>posts.includes('/api/chat')).toBeTruthy()
})

test('tool cancellation never sends, and the normal-chat alternative avoids the connector',async({page})=>{
  const {button,ask,posts}=actions(page)
  await page.route('**/api/chat',r=>r.fulfill({body:'{"text":"OK"}\n'}))
  await page.goto('/')
  await ask('Count weekdays in March 2027')
  await expect(page.getByLabel('End date')).toHaveValue('2027-03-31')
  await button('Review inputs').click()
  await button('Decline').click()
  await expect(button('Send as a normal chat instead')).toBeVisible()
  expect(posts).not.toContain('/api/chat')
  await button('Send as a normal chat instead').click()
  await expect.poll(()=>posts.includes('/api/chat')).toBeTruthy()
  expect(posts.filter(x=>x.endsWith('/run'))).toHaveLength(1)
})

test('compare two files with line references and display returned markup as text', async({page})=>{
  const {button,ask}=actions(page)
  await page.goto('/')
  await ask('Compare two documents')
  for (const [label,name,line] of [['Original document','Old.txt','12 May'],['Revised document','New.txt','19 May [Link](https://site.invalid)']]) {
    await page.getByLabel(label).setInputFiles({name,buffer:Buffer.from('Delivery\n'+line),mimeType:'text/plain'})
    await expect(page.getByText(name,{exact:true})).toBeVisible()
  }
  await button('Review inputs').click()
  await button('Allow once').click()
  await expect(page.locator('.chatToolResult')).toContainText('Earlier · line 2')
  await expect(page.locator('.chatToolResult')).toContainText('19 May')
  await expect(page.locator('.chatToolResult a')).toHaveCount(0)
})

test('real local OCR needs confirmation after every correction before MCP can run',async({page})=>{
  test.skip(process.platform!=='darwin','Apple Vision requires macOS 26 with Command Line Tools')
  const {button,posts}=actions(page)
  await page.goto('/')
  const png=await page.evaluate(()=>{
    const canvas=document.createElement('canvas')
    canvas.width=900;canvas.height=300
    const c=canvas.getContext('2d')!
    c.fillStyle='white';c.fillRect(0,0,900,300)
    c.font='58px Arial';c.fillStyle='black'
    c.fillText('Delivery 480',120,155)
    return canvas.toDataURL().split(',')[1]
  })
  await page.locator('.composer input[type=file]').setInputFiles({name:'Quote.png',mimeType:'image/png',buffer:Buffer.from(png,'base64')})
  await button('Read page locally').click()
  const input=page.getByLabel('Recognised text')
  await expect(input).toHaveValue(/480/,{timeout:50000})
  const check=page.getByRole('checkbox',{name:/I checked/})
  await check.check()
  await input.fill('Delivery 480 confirmed')
  await expect(button('Review inputs')).toBeDisabled()
  expect(posts).not.toContain('/api/connectors/run')
  await check.check()
  await button('Review inputs').click()
  await button('Allow once').click()
  await expect(page.locator('.connectorResult')).toContainText('Delivery 480 confirmed')
})

test('corporate permission notice is purely informational and has no access path',async({page})=>{
  const {button,posts}=actions(page)
  const outside:string[]=[]
  await page.route('**/*',r=>{
    if (new URL(r.request().url()).hostname==='127.0.0.1') return r.continue()
    outside.push(r.request().url());return r.abort()
  })
  await page.goto('/')
  await fromComposer(page,'Local tools')
  await button('Apps').click()
  await page.getByRole('button',{name:/Microsoft 365 · Softeria/}).click()
  const notice=page.getByRole('dialog',{name:'Ask IT before connecting'})
  await expect(notice).toContainText('corporate network')
  await expect(notice.getByRole('button')).toHaveCount(1)
  await button('Keep disabled').click()
  await expect(notice).not.toBeVisible()
  await expect(button('Permissions')).toBeVisible()
  expect(posts.filter(x=>x.startsWith('/api/connectors/') && !x.endsWith('/status'))).toEqual([])
  expect(outside).toEqual([])
})

test('supplier workflow approves each pair independently before creating a private draft',async({page})=>{
  const {button,posts}=actions(page)
  await page.goto('/')
  await fromComposer(page,'Local tools')
  const modal=page.getByRole('dialog',{name:'Local tools'})
  await modal.getByRole('button',{name:'Workflows',exact:true}).click()
  await page.getByRole('button',{name:/Review a supplier change/}).click()
  await page.getByLabel('Original workbook',{exact:true}).setInputFiles(workbook('March.xlsx',1400))
  await expect(page.getByLabel('Original workbook sheet')).toBeVisible()
  await page.getByLabel('Revised workbook',{exact:true}).setInputFiles(workbook('April.xlsx',1660))
  await page.getByLabel('Match rows by').selectOption('Item')
  await page.getByLabel('Amount column').selectOption('Cost')
  await button('Review inputs').click()
  await button('Allow once').click()
  await button('Next · Compare documents').click()
  await expect(modal).toContainText('Step 2 of 2')
  for (const [label,name,line] of [['Original document','Old.txt','12 May'],['Revised document','New.txt','19 May']]) {
    await page.getByLabel(label).setInputFiles({name,buffer:Buffer.from('Delivery\n'+line),mimeType:'text/plain'})
    await expect(page.getByText(name,{exact:true})).toBeVisible()
  }
  await button('Review inputs').click()
  await expect(button('Allow once')).toBeVisible()
  expect(posts.filter(x=>x.endsWith('/run'))).toHaveLength(1)
  await button('Allow once').click()
  await button('Insert into chat').click()
  const draft=page.getByLabel('Message Fold')
  await expect(draft).toHaveValue(/\+540/)
  await expect(draft).toHaveValue(/19 May/)
  await expect(draft).toHaveValue(/Write a decision brief/)
  expect(posts.filter(x=>x.endsWith('/run'))).toHaveLength(2)
  expect(posts).not.toContain('/api/chat')
})

test('CSV grouping consumes the attachment and the original rows do not follow the result',async({page})=>{
  const {button,ask,posts}=actions(page)
  await page.goto('/')
  const file=page.locator('.composer input[type=file]')
  await file.setInputFiles({name:'Costs.csv',mimeType:'text/csv',
    buffer:Buffer.from('Team,Cost,Internal\nSales,10.30,private-cell\nSales,2.50,sensitive')})
  await expect(page.getByLabel('Remove attachment')).toBeVisible()
  await ask('Group my CSV and sum Cost by Team')
  await expect(page.getByLabel('Group by')).toHaveValue('Team')
  await expect(page.getByLabel('Amount column')).toHaveValue('Cost')
  await button('Review inputs').click()
  await button('Allow once').click()
  await expect(page.locator('.chatToolResult')).toContainText('12.80')
  await expect(page.getByLabel('Remove attachment')).toHaveCount(0)
  await expect(page.locator('.chatToolResult')).not.toContainText('private-cell')
  expect(posts).not.toContain('/api/chat')
})

test('tool selection failure preserves the draft and does not send anything to the model',async({page})=>{
  const {button,ask,posts}=actions(page)
  await page.route('**/api/connectors/draft',r=>r.abort())
  await page.goto('/')
  await ask('Compare two spreadsheets')
  await expect(button('Send as a normal chat instead')).toBeVisible()
  await button('Cancel').click()
  await expect(page.getByLabel('Message Fold')).toHaveValue('Compare two spreadsheets')
  expect(posts).not.toContain('/api/chat')
  expect(posts).not.toContain('/api/connectors/run')
})

test('a chat workbook stays selected when switching spreadsheet tools',async({page})=>{
  const {button}=actions(page)
  await page.goto('/')
  await page.locator('.composer input[type=file]').setInputFiles(workbook('March.xlsx',1400))
  await expect(page.getByText('March.xlsx',{exact:true})).toBeVisible()
  await page.getByRole('button',{name:/^Compare sheets/}).click()
  await expect(page.getByLabel('Original workbook sheet')).toBeVisible()
  await expect(page.getByText('March.xlsx',{exact:true})).toBeVisible()
  await button('Cancel').click()
})
