import {expect, test, type Request} from '@playwright/test'
import {spawn} from 'node:child_process'
import {once} from 'node:events'
import type {ProjectContext} from '../src/client'
import { fromLibrary, recentChats } from './navigation'

type Matches = ProjectContext['matches']
const file:Matches[number] = {kind:'file', name:'Benefits.txt', section:2, excerpt:'Staff receive 22 days of annual leave.', match:'semantic'}
const note:Matches[number] = {kind:'memory', name:'Writing style', section:1, excerpt:'Use British spelling and full dates.', match:'preference'}

test('main chat keeps local sources and history within the selected project and memory setting', async ({page,request})=>{
  const child=spawn('.venv/bin/python',['-B','tests/project_server.py'],{
    cwd:'..', env:{...process.env,PYTHONPATH:'.'},stdio:['ignore','pipe','inherit'],
  })
  try {
    const url=(await Promise.race([once(child.stdout,'data'),once(child,'exit')]))[0].toString().trim()
    expect(url).toMatch(/^http:\/\/127\.0\.0\.1:\d+$/)
    await expect.poll(async()=>request.get(url+'/api/status').then(r=>r.status()).catch(()=>0),{timeout:15000}).toBe(200)
    const errors:string[]=[]
    page.on('pageerror',err=>errors.push(err.message))
    const calls:Request[]=[]
    let matches:Matches=[]
    await page.route('**/*',route=>{
      const req=route.request()
      const target=new URL(req.url())
      if (target.origin!==url) {
        errors.push('Unexpected request to '+target.origin)
        return route.abort()
      }
      if (target.pathname!=='/api/chat') return route.continue()
      calls.push(req)
      const packets:object[]=[]
      const scoped=req.postDataJSON().project
      if (scoped) packets.push({projectContext:{semantic:true,matches}})
      const refs=matches.map((_,i)=>' ['+(i+1)+']').join('')
      packets.push({text:(scoped?'Private ':'')+'Reply '+calls.length+refs+'.'},{done:true})
      return route.fulfill({contentType:'application/x-ndjson',body:packets.map(p=>JSON.stringify(p)+'\n').join('')})
    })
    const button=(name:string)=>page.getByRole('button',{name,exact:true})
    const input=page.getByLabel('Message Fold')
    const panel=page.getByRole('dialog')
    const project=button('Project')
    const memory=panel.getByRole('switch',{name:'Personal memory'})
    let token=''
    async function send(prompt:string, scope?:{id:string;memory:boolean}, sources:Matches=[]) {
      matches=sources
      const index=calls.length
      await input.fill(prompt)
      await button('Send message').click()
      await expect(page.locator('.markdown').last()).toContainText('Reply '+(index+1))
      expect(calls).toHaveLength(index+1)
      const req=calls[index]
      const body=req.postDataJSON()
      expect(body.project).toEqual(scope)
      expect(req.headers()['x-fold-session']).toBe(scope ? token : undefined)
      expect(req.postData()).not.toContain(file.excerpt)
      expect(req.postData()).not.toContain(note.excerpt)
      if (token) expect(req.postData()).not.toContain(token)
      if (!scope) expect(req.postData()).not.toMatch(/Atlas|Orion|private/i)
      return body
    }

    await page.goto(url)
    await send('Hello')
    const draft='How much holiday do I get? Write a private note.'
    await input.fill(draft)
    await project.click()
    await panel.getByLabel('Vault passphrase').fill('disposable test vault')
    await panel.getByLabel('Confirm passphrase').fill('disposable test vault')
    const unlock=page.waitForResponse(url+'/api/projects/unlock')
    await button('Create vault').click()
    token=(await (await unlock).json()).token
    expect(token).toBeTruthy()
    async function createProject(name:string) {
      await panel.getByLabel('Project name').fill(name)
      await button('Create project').click()
      await expect(panel.getByLabel('Choose project').locator('option:checked')).toHaveText(name)
      return panel.getByLabel('Choose project').inputValue()
    }
    const orion=await createProject('Orion')
    await button('Add memory').click()
    await panel.getByLabel('Title').fill('Office')
    await panel.getByLabel('Personal memory').fill('The office is in Cardiff.')
    await button('Save to project').click()
    await expect(button('Delete Office')).toBeVisible()
    await button('New project').click()
    const atlas=await createProject('Atlas')
    await button('Add memory').click()
    await panel.getByLabel('Title').fill(note.name)
    await panel.getByLabel('Personal memory').fill(note.excerpt)
    await button('Save to project').click()
    await expect(button('Delete '+note.name)).toBeVisible()
    await panel.locator('input[type=file]').setInputFiles({
      name:file.name,mimeType:'text/plain',buffer:Buffer.from(file.excerpt),
    })
    await expect(button('Delete '+file.name)).toBeVisible()
    await expect(memory).toBeChecked()
    await button('Use project in chat').click()
    await expect(input).toHaveValue(draft)
    await expect(project).toContainText('Atlas')
    await expect(project).toContainText('Memory on')

    const full={id:atlas,memory:true}
    const first=await send(draft,full,[file,note])
    expect(first.messages).toEqual([{role:'user',text:draft}])
    const citations=page.locator('.markdown button.cite')
    await expect(citations).toHaveCount(2)
    await citations.last().click()
    const rows=page.locator('.projectSources li')
    await expect(rows.last()).toBeFocused()
    await expect(rows.last().locator('.site')).toContainText('Personal memory')
    await expect(rows.last().locator('p')).toHaveText(note.excerpt)
    await citations.first().click()
    await expect(rows.first()).toBeFocused()
    await expect(rows.first().locator('.site')).toContainText('Passage 2 · Semantic match')
    await expect(rows.first().locator('p')).toHaveText(file.excerpt)
    await page.screenshot({path:'../.tools/semantic-evidence.png'})
    const followup=await send('Shorten my private note.',full,[file])
    expect(followup.messages).toHaveLength(3)
    expect(followup.messages[0].text).toBe(draft)
    expect(followup.messages[1]).toMatchObject({role:'assistant',text:expect.stringContaining('Reply 2')})

    await project.click()
    await memory.click()
    await expect(memory).not.toBeChecked()
    await expect(button('Orion')).toBeDisabled()
    await button('Close project picker').click()
    await expect(project).toContainText('Memory off')
    await button('Back to workspace').click()
    await expect(project).toContainText('Atlas')
    await expect(project).toContainText('Memory off')
    await expect(page.getByRole('tabpanel')).not.toContainText('Hello')
    await (await recentChats(page)).getByText('Hello',{exact:true}).click()
    const filesOnly=await send('Private leave dates?',{id:atlas,memory:false},[file])
    expect(filesOnly.messages).toEqual([{role:'user',text:'Private leave dates?'}])
    await button('Save chat to a project').click()
    await expect(panel.getByLabel('Title')).toHaveValue('Private leave dates?')
    await expect(panel.getByLabel('Chat snapshot')).toHaveValue(/^((?!private note|Hello)[\s\S])*$/i)
    await expect(panel.getByLabel('Choose project')).toHaveValue(atlas)
    await panel.getByLabel('Choose project').selectOption(orion)
    await expect(panel.getByLabel('Chat snapshot')).toHaveCount(0)
    await button('Review import').click()
    await expect(panel.getByLabel('Chat snapshot')).toHaveValue(/Private leave dates/)
    await button('Close dialog').click()
    await button('Web').click()
    await page.getByLabel('Web search or HTTPS link').fill('public holidays')
    const web=await send('Show a table.')
    expect(web.web).toEqual({kind:'search',value:'public holidays'})
    await expect(project).toContainText('Memory off')
    const resumed=await send('Private travel plans?',{id:atlas,memory:false})
    expect(resumed.messages).toEqual([
      {role:'user',text:'Private leave dates?'},
      {role:'assistant',text:expect.stringContaining('Private Reply')},
      {role:'user',text:'Private travel plans?'},
    ])
    await expect(page.locator('.projectSources').last()).toContainText('No relevant passages')

    await project.click()
    await memory.click()
    await button('Orion').click()
    const switched=await send('Private office location?',{id:orion,memory:true})
    expect(switched.messages).toEqual([{role:'user',text:'Private office location?'}])
    await button('Save chat to a project').click()
    await expect(panel.getByLabel('Choose project')).toHaveValue(orion)
    await expect(panel.getByLabel('Title')).toHaveValue('Private office location?')
    await expect(panel.getByLabel('Chat snapshot')).toHaveValue(/Private office location/)
    await expect(panel.getByLabel('Chat snapshot')).not.toHaveValue(/leave dates|travel plans|private note/i)
    await button('Close dialog').click()
    await button('Remove project').click()
    await send('Ordinary conversation.')
    await project.click()
    await button('Atlas').click()
    await expect(project).toContainText('Atlas')

    // Editing a fact clears old evidence and stops previous answers from resurfacing it.
    await button('Projects').click()
    await panel.getByLabel('Choose project').selectOption(atlas)
    await panel.getByRole('button',{name:/^Writing style/}).click()
    await button('Edit memory').click()
    await panel.getByLabel('Personal memory').fill('Limit drafts to two paragraphs.')
    await button('Save to project').click()
    await expect(button('Add files')).toBeVisible()
    await button('Close dialog').click()
    await expect(page.getByText(note.excerpt,{exact:true})).toHaveCount(0)
    const refreshed=await send('Private question after an edit.',full,[file])
    expect(refreshed.messages).toEqual([{role:'user',text:'Private question after an edit.'}])
    // Extraction must not receive the project, a session header or earlier turns.
    // Its result still belongs to the project when saving history or locking.
    await fromLibrary(page,'Prompt library')
    await panel.getByRole('button',{name:/Action items/}).click()
    const extracted=await send('Meeting marker X7. Pat will book a room.')
    expect(extracted.mode).toBe('actions')
    expect(extracted.messages).toEqual([{role:'user',text:'Meeting marker X7. Pat will book a room.'}])
    await button('Save chat to a project').click()
    await expect(panel.getByLabel('Chat snapshot')).toHaveValue(/Meeting marker X7/)
    await button('Close dialog').click()
    await button('Projects').click()
    await button('Lock').click()
    await expect(panel.getByLabel('Vault passphrase')).toBeVisible()
    await button('Close dialog').click()
    await expect(button('Remove project')).toHaveCount(0)
    await expect(page.locator('.projectSources')).toHaveCount(0)
    await expect(citations).toHaveCount(0)
    const ordinary=await send('Hello again.')
    expect(JSON.stringify(ordinary)).not.toContain('Meeting marker X7')
    await project.click()
    await expect(panel.getByLabel('Vault passphrase')).toBeVisible()

    // An expired session must never retry the same question as ordinary chat.
    await panel.getByLabel('Vault passphrase').fill('disposable test vault')
    await button('Unlock').click()
    await panel.getByLabel('Choose project').selectOption(atlas)
    await button('Use project in chat').click()
    await expect(project).toContainText('Atlas')
    const sent=calls.length
    await page.route(url+'/api/chat',route=>route.fulfill({
      status:401,json:{detail:'Unlock your projects to continue.'},
    }),{times:1})
    await input.fill('Private question after inactivity.')
    await button('Send message').click()
    await expect(button('Remove project')).toHaveCount(0)
    await expect(button('Send message')).toBeVisible()
    expect(calls).toHaveLength(sent)
    await send('After expiry.')
    expect(await page.evaluate(()=>[localStorage.length,sessionStorage.length])).toEqual([0,0])
    expect(errors).toEqual([])
  } finally {child.kill('SIGTERM')}
})
