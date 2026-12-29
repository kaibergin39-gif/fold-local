import {expect, test} from '@playwright/test'
import {spawn} from 'node:child_process'
import {once} from 'node:events'
import { fromLibrary } from './navigation'

test('encrypted defaults persist across replies and chats, pause on lock and resume after unlock', async ({page, request})=>{
  const child = spawn('.venv/bin/python',['-B','tests/project_server.py'],{
    cwd:'..', env:{...process.env,PYTHONPATH:'.'},stdio:['ignore','pipe','inherit'],
  })
  try {
    const url = (await Promise.race([once(child.stdout,'data'),once(child,'exit')]))[0].toString().trim()
    expect(url).toMatch(/^http:\/\/127\.0\.0\.1:\d+$/)
    expect(url).not.toBe('http://127.0.0.1:8765')
    await expect.poll(async()=>request.get(url+'/api/status').then(r=>r.status()).catch(()=>0),{timeout:15000}).toBe(200)
    const errors:string[] = []
    page.on('pageerror',err=>errors.push(err.message))
    await page.route('**/*',route=>{
      if (new URL(route.request().url()).origin===url) return route.continue()
      errors.push('Unexpected request outside the disposable server')
      return route.abort()
    })
    // Only inference is simulated. Skills and the encrypted vault use the real API.
    let replies = 0
    await page.route(url+'/api/chat',route=>{
      const text = (route.request().postDataJSON().skills ? 'Private answer ' : 'Ordinary answer ') + ++replies
      return route.fulfill({contentType:'application/x-ndjson',body:JSON.stringify({text})+'\n{"done":true}\n'})
    })
    const button = (name:string)=>page.getByRole('button',{name,exact:true})
    const panel = page.getByRole('dialog')
    const library = panel.getByRole('group',{name:'Encrypted library'})
    const input = page.getByLabel('Message Fold')
    const attached = button('Remove skill Orchard')
    const secret = 'Temporary passphrase for skill testing'
    const instructions = 'Always start the reply with the private marker ORCHARD-423.'
    async function unlock(create=false) {
      await panel.getByLabel('Vault passphrase').fill(secret)
      if (create) await panel.getByLabel('Confirm passphrase').fill(secret)
      const opening = page.waitForResponse(url+'/api/projects/unlock')
      await button(create ? 'Create vault' : 'Unlock').click()
      const {token} = await (await opening).json()
      expect(token).toBeTruthy()
      await expect(button('Lock')).toBeVisible()
      await button('Close dialog').click()
      return token
    }
    async function openSkills(defaults=false) {
      if (defaults) await fromLibrary(page,'Skills')
      else await button('Choose skills').click()
      await expect(button('Import skill')).toBeEnabled()
      await expect(panel.getByRole('group',{name:'Superpowers'})).toBeVisible()
    }
    async function noPrivateStorage(id:string,token:string) {
      const stored = await page.evaluate(()=>JSON.stringify([localStorage,sessionStorage]))
      for (const value of [id,id.slice(6),token,'Orchard','ORCHARD-423','Private prompt','Private answer',secret]) {
        expect(stored).not.toContain(value)
      }
    }
    async function send(prompt:string, saved?:{id:string; token:string}) {
      const turn = replies+1
      const sent = page.waitForRequest(url+'/api/chat')
      if (prompt) {
        await input.fill(prompt)
        await button('Send message').click()
      } else await button('Retry').click()
      const req = await sent
      expect(req.headers()['x-fold-session']).toBe(saved?.token)
      expect(req.postDataJSON().skills).toEqual(saved ? [{id:saved.id}] : undefined)
      expect(req.postData()).not.toContain('ORCHARD-423')
      expect(req.postData()).not.toContain('Private answer')
      if (prompt) expect(req.postDataJSON().messages).toEqual([{role:'user',text:prompt}])
      await expect(page.getByRole('log')).toContainText((saved ? 'Private answer ' : 'Ordinary answer ')+turn)
      await expect(attached).toHaveCount(saved ? 1 : 0)
      await expect(button('Retry')).toBeVisible()
    }

    await page.goto(url)
    await openSkills()
    await panel.getByLabel('Skill file').setInputFiles({
      name:'SKILL.md',mimeType:'text/markdown',buffer:Buffer.from('---\nname: Orchard\n---\n'+instructions),
    })
    await expect(panel.getByLabel('Skill instructions')).toHaveText(instructions)
    await button('Unlock Projects').click()
    const token = await unlock(true)
    await openSkills(true)
    await button('Preview Orchard').click()
    const saving = page.waitForResponse(r=>r.url()===url+'/api/skills' && r.request().postDataJSON().op==='save')
    await button('Save encrypted').click()
    const {skill} = await (await saving).json()
    expect(skill.id).toMatch(/^vault\/[0-9a-f]{32}$/)
    await expect(panel.getByText('Saved to your encrypted library.')).toBeVisible()
    await button('Select skill').click()
    await expect(library.getByRole('checkbox',{name:'Select Orchard'})).toBeChecked()
    const defaults = page.waitForRequest(r=>r.url()===url+'/api/skills' && r.postDataJSON().op==='defaults')
    await button('Save defaults').click()
    const preference = await defaults
    expect(preference.headers()['x-fold-session']).toBe(token)
    expect(preference.postDataJSON()).toEqual({op:'defaults',ids:[skill.id]})
    await expect(attached).toBeVisible()

    const saved = {id:skill.id,token}
    await send('Private prompt one',saved)
    await send('',saved) // Explicit retry reuses this turn's ID while unlocked.
    await send('Private prompt two',saved)
    await page.getByRole('button',{name:/^New chat/}).click()
    await expect(attached).toBeVisible()
    await send('Private prompt in a new chat',saved)
    await noPrivateStorage(skill.id,token)
    await button('Projects').click()
    await button('Lock').click()
    await expect(panel.getByLabel('Vault passphrase')).toBeVisible()
    await button('Close dialog').click()
    await expect(attached).toHaveCount(0)
    await expect(button('Retry')).toHaveCount(0)
    await expect(page.getByRole('log')).not.toContainText('Orchard')
    await openSkills()
    await expect(library).toHaveCount(0)
    await expect(button('Preview Orchard')).toHaveCount(0)
    await button('Close dialog').click()
    await send('A fresh question after locking')

    // Built-in and vault defaults have different lifetimes. Neither should
    // clear the other, and no private data should go into browser storage.
    await openSkills(true)
    await panel.getByRole('checkbox',{name:'Select Writing plans'}).check()
    await button('Save defaults').click()
    await expect(button('Remove skill Writing plans')).toBeVisible()
    await page.reload()
    await expect(button('Remove skill Writing plans')).toBeVisible()
    await expect(attached).toHaveCount(0)
    await button('Projects').click()
    const restored = await unlock()
    expect(restored).not.toBe(token)
    await expect(attached).toBeVisible()
    await expect(page.locator('.attachedSkills .file')).toHaveText(['Writing plans','Orchard'])
    await openSkills(true)
    await button('Deselect Writing plans').click()
    await button('Save defaults').click()
    await expect(button('Remove skill Writing plans')).toHaveCount(0)
    await send('Private prompt three',{id:skill.id,token:restored})
    await openSkills(true)
    await expect(library.getByRole('checkbox',{name:'Select Orchard'})).toBeChecked()
    await button('Preview Orchard').click()
    await expect(panel.getByLabel('Skill instructions')).toHaveText(instructions)
    await button('Delete skill').click()
    await button('Confirm deletion').click()
    await expect(button('Import skill')).toBeEnabled()
    await expect(button('Preview Orchard')).toHaveCount(0)
    await button('Close dialog').click()
    await expect(attached).toHaveCount(0)
    await expect(button('Retry')).toHaveCount(0)
    await send('A fresh question after deletion')
    await openSkills()
    await expect(library).toHaveCount(0)
    await expect(button('Preview Orchard')).toHaveCount(0)
    await noPrivateStorage(skill.id,restored)
    expect(errors).toEqual([])
  } finally {child.kill('SIGTERM')}
})
