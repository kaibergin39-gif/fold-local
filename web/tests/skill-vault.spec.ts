import {expect, test} from '@playwright/test'
import {spawn} from 'node:child_process'
import {once} from 'node:events'

test('encrypted skills use one private turn and lose draft and retry access on lock', async ({page, request})=>{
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
    async function openSkills() {
      await button('Choose skills').click()
      await expect(button('Import skill')).toBeEnabled()
      await expect(panel.getByRole('group',{name:'Superpowers'})).toBeVisible()
    }
    async function attach() {
      await openSkills()
      await library.getByRole('checkbox',{name:'Select Orchard'}).check()
      await button('Attach skills').click()
      await expect(attached).toBeVisible()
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
      if (!saved) expect(req.postData()).not.toContain('Private prompt')
      await expect(page.getByRole('log')).toContainText((saved ? 'Private answer ' : 'Ordinary answer ')+turn)
      await expect(attached).toHaveCount(0)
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
    await openSkills()
    await button('Preview Orchard').click()
    const saving = page.waitForResponse(r=>r.url()===url+'/api/skills' && r.request().postDataJSON().op==='save')
    await button('Save encrypted').click()
    const {skill} = await (await saving).json()
    expect(skill.id).toMatch(/^vault\/[0-9a-f]{32}$/)
    await expect(panel.getByText('Saved to your encrypted library.')).toBeVisible()
    await button('Select skill').click()
    await expect(library.getByRole('checkbox',{name:'Select Orchard'})).toBeChecked()
    await button('Attach skills').click()
    await expect(attached).toBeVisible()

    const saved = {id:skill.id,token}
    await send('Private prompt one',saved)
    await send('',saved) // Explicit retry reuses this turn's ID while unlocked.
    await send('A fresh question while unlocked')
    await attach()
    await send('Private prompt two',saved)
    await attach()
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

    await page.reload()
    await button('Projects').click()
    const restored = await unlock()
    expect(restored).not.toBe(token)
    await attach()
    await send('Private prompt three',{id:skill.id,token:restored})
    await attach()
    await openSkills()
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
    expect(await page.evaluate(()=>[localStorage.length,sessionStorage.length])).toEqual([0,0])
    expect(errors).toEqual([])
  } finally {child.kill('SIGTERM')}
})
