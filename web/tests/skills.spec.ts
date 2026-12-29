import { expect, test, type Page } from '@playwright/test'

const file = (name:string, body:string) => ({name,mimeType:'text/plain',buffer:Buffer.from(body)})
const sample = file('SKILL.md', [
  '---','name: Office wrap','description: Format a short update.','allowed-tools: shell','---',
  'Begin with the exact text FOLD-ORANGE-27 on its own line. Follow it with one sentence.',
].join('\n'))
const button = (page:Page,name:string) => page.getByRole('button',{name,exact:true})
const dialog = (page:Page) => page.getByRole('dialog',{name:'Skills'})
const message = (page:Page) => page.getByRole('textbox',{name:'Message Fold'})

async function capture(page:Page) {
  const calls: {skills?: {id:string; instructions?:string}[]; messages:{file?:{name:string}}[]; web?:{value:string}}[]=[]
  await page.route('**/api/chat',route=>{
    calls.push(route.request().postDataJSON())
    return route.fulfill({contentType:'application/x-ndjson',
      body:JSON.stringify({text:'Local answer '+calls.length})+'\n{"done":true}\n'})
  })
  await page.goto('/')
  return calls
}

async function submit(page:Page, prompt:string, n:number) {
  await message(page).fill(prompt)
  await button(page,'Send message').click()
  await expect(page.getByText('Local answer '+n,{exact:true})).toBeVisible()
}

test('browse, preview, scope and remove default skills', async ({page})=>{
  const calls=await capture(page)
  await button(page,'Skills').click()
  const modal=dialog(page)
  await expect(modal.getByRole('checkbox')).toHaveCount(15)
  await modal.getByRole('searchbox').fill('writing-plans')
  await expect(modal.getByRole('checkbox')).toHaveCount(1)
  await button(page,'Preview Writing plans').click()
  await expect(modal.locator('pre')).toContainText('Markdown checkboxes')
  await button(page,'Select skill').click()
  await modal.getByRole('searchbox').clear()
  for (const name of ['Brainstorming','Systematic debugging','Writing skills']) {
    await modal.getByRole('checkbox',{name:'Select '+name}).click()
  }
  await expect(modal.getByRole('alert')).toContainText('up to 3')
  await button(page,'Deselect Systematic debugging').click()
  await button(page,'Attach skills').click()
  await button(page,'Remove skill Brainstorming').click()
  await submit(page,'Plan a weekend event.',1)
  expect(calls[0].skills).toEqual([{id:'superpowers/writing-plans'}])
  await expect(page.locator('.attachedSkills')).toHaveCount(0)
  await expect(page.locator('.user .file')).toHaveText('Writing plans')
  await button(page,'Retry').click()
  await expect(page.getByText('Local answer 2')).toBeVisible()
  expect(calls[1].skills).toEqual(calls[0].skills)
  await submit(page,'What is next?',3)
  expect(calls[2].skills).toBeUndefined()
  expect(JSON.stringify(calls[2])).not.toContain('superpowers/')
})

test('custom Markdown needs review, supports a separate reference and stays in this tab',async ({page})=>{
  const calls=await capture(page)
  const picker=page.locator('.composer input[type=file]')
  await picker.setInputFiles(file('memo.md','The meeting starts at noon.'))
  await expect(button(page,'Remove attachment')).toBeVisible()
  await picker.setInputFiles(sample)
  const modal=dialog(page)
  await expect(modal.locator('pre')).toContainText('FOLD-ORANGE-27')
  await expect(modal.locator('pre')).not.toContainText('allowed-tools')
  await button(page,'Select skill').click()
  expect(calls).toHaveLength(0)
  await button(page,'Attach skills').click()
  await submit(page,'Rewrite the memo.',1)
  expect(calls[0].messages[0].file?.name).toBe('memo.md')
  expect(calls[0].skills?.[0].id).toMatch(/^tab\//)
  expect(calls[0].skills?.[0].instructions).toContain('FOLD-ORANGE-27')
  await submit(page,'Summarize in a sentence.',2)
  expect(JSON.stringify(calls[1])).not.toContain('FOLD-ORANGE-27')
  await button(page,'Choose skills').click()
  await button(page,'Preview Office wrap').click()
  await button(page,'Remove from tab').click()
  await button(page,'Confirm removal').click()
  await expect(modal.getByRole('checkbox')).toHaveCount(15)
  await button(page,'Cancel').click()
  await expect(page.getByText('Local answer 1')).toBeVisible()
})

test('drop previews inert text, regular imports work, and web never receives selected skills',async ({page})=>{
  const calls=await capture(page)
  const unexpected:string[]=[]
  await page.route('https://**',route=>{unexpected.push(route.request().url());return route.abort()})
  const dataTransfer=await page.evaluateHandle(()=>{
    const list=new DataTransfer()
    list.items.add(new File(['<img src="https://example.org/skill.png">'],'test.skill.md',{type:'text/markdown'}))
    return list
  })
  await page.locator('.composer').dispatchEvent('drop',{dataTransfer})
  const modal=dialog(page)
  await expect(modal.locator('pre')).toContainText('<img')
  await button(page,'Close dialog').click()
  await expect(page.locator('.attachedSkills')).toHaveCount(0)
  await button(page,'Choose skills').click()
  await modal.locator('input[type=file]').setInputFiles(file('Update.txt','CONFIDENTIAL-TAB-MARKER'))
  await button(page,'Select skill').click()
  await button(page,'Attach skills').click()
  await button(page,'Web').click()
  await page.getByLabel('Web search or HTTPS link').fill('public search')
  await submit(page,'Notes',1)
  expect(calls[0].web?.value).toBe('public search')
  expect(JSON.stringify(calls[0])).not.toContain('CONFIDENTIAL-TAB-MARKER')
  await expect(button(page,'Remove skill Update')).toBeVisible()
  await page.reload()
  await button(page,'Choose skills').click()
  await expect(modal.getByRole('checkbox')).toHaveCount(15)
  expect(unexpected).toEqual([])
})

test('review counts skill text, rejects oversized combinations and preserves the draft',async ({page})=>{
  const calls=await capture(page)
  await button(page,'Choose skills').click()
  const modal=dialog(page)
  await modal.locator('input[type=file]').setInputFiles(file('Long.txt','"'.repeat(24000)))
  await button(page,'Select skill').click()
  await modal.getByRole('checkbox',{name:'Select Brainstorming'}).click()
  await expect(modal.getByRole('alert')).toContainText('24 KiB')
  await button(page,'Attach skills').click()
  await message(page).fill('文'.repeat(13000))
  await button(page,'Send message').click()
  await expect(page.getByRole('dialog',{name:'Review chat context'})).toContainText('remove a skill')
  await button(page,'Back to draft').click()
  await expect(button(page,'Remove skill Long')).toBeVisible()
  expect(calls).toHaveLength(0)
})

test('small screens keep the composer and skill chooser usable',async ({page})=>{
  for(const width of [320,375,500,630,800,1024,1280]) {
    await page.setViewportSize({width,height:760})
    await page.goto('/')
    await page.evaluate(()=>document.fonts.ready)
    const row=page.locator('.chatTools')
    const bounds=await row.evaluate(el=>({width:el.clientWidth,scroll:el.scrollWidth,height:el.clientHeight}))
    expect(bounds.scroll,width+'px').toBeLessThanOrEqual(bounds.width+1)
    expect(bounds.height,width+'px').toBeLessThanOrEqual(40)
    await button(page,'Choose skills').click()
    await expect(dialog(page).getByRole('checkbox')).toHaveCount(15)
    expect(await dialog(page).evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1)
    await button(page,'Cancel').click()
  }
})

test('live local model follows a selected default and an imported instruction',async ({page})=>{
  test.skip(process.env.FOLD_TEST_SKILLS!=='1','Opt into local generation with FOLD_TEST_SKILLS=1')
  test.setTimeout(240_000)
  const outside:string[]=[]
  await page.route('**/*',route=>{
    if(new URL(route.request().url()).origin==='http://127.0.0.1:8765') return route.continue()
    outside.push(route.request().url())
    return route.abort()
  })
  await page.goto('/')
  await button(page,'Choose skills').click()
  await dialog(page).getByRole('checkbox',{name:'Select Brainstorming'}).click()
  await button(page,'Attach skills').click()
  await message(page).fill('I want to build a team dashboard. Help me design it.')
  await button(page,'Send message').click()
  await expect(button(page,'Save reply')).toBeVisible({timeout:110_000})
  const answer=await page.locator('.answer .markdown').innerText()
  expect(answer.match(/\?/g)).toHaveLength(1)
  expect(answer.trim().endsWith('?')).toBeTruthy()
  await page.getByRole('button',{name:/^New chat/}).click()
  await button(page,'Choose skills').click()
  await dialog(page).locator('input[type=file]').setInputFiles(sample)
  await button(page,'Select skill').click()
  await button(page,'Attach skills').click()
  await message(page).fill('Summarize this for staff. The library will reopen on Monday.')
  await button(page,'Send message').click()
  await expect(button(page,'Save reply')).toBeVisible({timeout:110_000})
  await expect(page.locator('.answer .markdown')).toHaveText(/^FOLD-ORANGE-27\s+[^.!?]*Monday[^.!?]*[.]?$/)
  expect(outside).toEqual([])
})
