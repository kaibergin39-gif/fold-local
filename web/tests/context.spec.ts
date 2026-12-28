import {test, expect} from '@playwright/test'

for (const choice of ['Send with excerpts','Send latest only']) {
  test('large attachments require review before inference · '+choice,async({page})=>{
    const messages:{text:string;file?:{text:string}}[][]=[]
    await page.route('**/api/status',route=>route.fulfill({json:{app:'fold',model:'neutrino-2',state:'ready'}}))
    await page.route('**/api/chat',route=>{
      messages.push(route.request().postDataJSON().messages)
      return route.fulfill({contentType:'application/x-ndjson',body:'{"text":"Read."}\n{"done":true}\n'})
    })
    await page.goto('/')
    const button=(name:string)=>page.getByRole('button',{name,exact:true})
    const input=page.getByLabel('Message Fold')
    const sent=page.locator('.markdown')
    for(let i=1;i<=3;i++) {
      const body='a '.repeat(7600)+'Forecast for Atlas '+i+'\n'+'b '.repeat(4200)
      await page.locator('input[type=file]').setInputFiles({
        name:i+'.txt',mimeType:'text/plain',buffer:Buffer.from(body),
      })
      await expect(page.locator('.composer .file')).toContainText(i+'.txt')
      await input.fill('Forecast for Atlas?')
      await button('Send message').click()
      if (i<3) await expect(sent).toHaveCount(i)
    }
    const panel=page.getByRole('dialog',{name:'Review chat context'})
    await expect(panel).toBeVisible()
    await panel.getByText('1.txt',{exact:true}).click()
    await expect(panel.locator('details[open]')).toContainText('Forecast for Atlas 1')
    await button('Cancel').click()
    expect(messages).toHaveLength(2)
    await expect(input).toHaveValue('Forecast for Atlas?')
    await expect(page.locator('.composer .file')).toContainText('3.txt')
    await button('Send message').click()
    await button(choice).click()
    await expect(sent).toHaveCount(3)
    const request=messages[2]
    expect(request).toHaveLength(choice==='Send latest only'?1:5)
    expect(request.at(-1)?.file?.text.length).toBeGreaterThan(23000)
    if(request.length>1) {
      expect(request[0].file?.text).toContain('Forecast for Atlas 1')
      expect(request[2].file?.text).toContain('Forecast for Atlas 2')
      expect(request[0].file?.text.length).toBeLessThan(1400)
    }
  })
}
