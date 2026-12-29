import { expect, test } from '@playwright/test'
import { spawn } from 'node:child_process'
import { once } from 'node:events'

test('Workspace opens the selected project, file, chat snapshot and schedule without running anything',async({page,request})=>{
  const child=spawn('.venv/bin/python',['-B','tests/project_server.py'],{
    cwd:'..',env:{...process.env,PYTHONPATH:'.'},stdio:['ignore','pipe','inherit'],
  })
  try {
    const url=(await Promise.race([once(child.stdout,'data'),once(child,'exit')]))[0].toString().trim()
    expect(url).toMatch(/^http:\/\/127\.0\.0\.1:\d+$/)
    await expect.poll(()=>request.get(url+'/api/status').then(r=>r.status()).catch(()=>0),{timeout:15000}).toBe(200)
    const unexpected:string[]=[]
    page.on('pageerror',err=>unexpected.push(err.message))
    page.on('filechooser',()=>unexpected.push('Opened the file picker without a click'))
    page.on('request',req=>{
      if (new URL(req.url()).origin!==url || req.url()===url+'/api/chat') unexpected.push(req.url())
      if (req.url()===url+'/api/projects/manage' && req.postDataJSON().op==='run') unexpected.push('Ran a task')
    })
    const button=(name:string)=>page.getByRole('button',{name,exact:true})
    const dialog=page.getByRole('dialog')
    const within=(name:string)=>dialog.getByRole('button',{name,exact:true})
    const tab=(name:string)=>page.getByRole('tab',{name,exact:true})
    const row=(name:string)=>page.getByRole('tabpanel').getByRole('button',{name,exact:true})
    const projectName=dialog.getByLabel('Choose project').locator('option:checked')
    const input=page.getByLabel('Message Fold')
    await page.goto(url)
    await button('Projects').click()
    await dialog.getByLabel('Vault passphrase').fill('isolated studio workspace')
    await dialog.getByLabel('Confirm passphrase').fill('isolated studio workspace')
    const unlock=page.waitForResponse(url+'/api/projects/unlock')
    await within('Create vault').click()
    const {token}=await (await unlock).json()
    await dialog.getByLabel('Project name').fill('Studio')
    await within('Create project').click()
    await expect(projectName).toHaveText('Studio')
    const project=await dialog.getByLabel('Choose project').inputValue()
    await within('Use project in chat').click()
    await input.fill('My unsent draft')
    await tab('Files').click()
    await button('Add project files').click()
    await expect(projectName).toHaveText('Studio')
    await expect(within('Add files')).toBeFocused()
    await dialog.locator('input[type=file]').setInputFiles({
      name:'Brief.txt',mimeType:'text/plain',buffer:Buffer.from('Production begins on Wednesday.'),
    })
    await expect(within('Delete Brief.txt')).toBeVisible()

    // Put another project first. Opening a row must use its recorded project ID.
    for (const data of [{op:'add',project,kind:'chat',name:'Launch notes',text:'Approved mockup.'},
                        {op:'new',name:'Unrelated project'}]) {
      const saved=await request.post(url+'/api/projects/manage',{
        headers:{'x-fold':'1','x-fold-session':token},data,
      })
      expect(saved.ok()).toBe(true)
    }
    await within('Close dialog').click()
    await tab('Files').click()
    await row('Brief.txt').click()
    await expect(projectName).toHaveText('Studio')
    await expect(dialog.getByText('Production begins on Wednesday.')).toBeVisible()
    await within('Back to library').click()
    await expect(within('Add files')).toBeVisible()
    await within('Close dialog').click()
    await tab('Chats').click()
    await row('Launch notes').click()
    await expect(dialog.getByText('Approved mockup.')).toBeVisible()
    await within('Close dialog').click()
    await expect(input).toHaveValue('My unsent draft')
    await expect(button('Remove attachment')).toHaveCount(0)

    await tab('Workflows').click()
    await button('Schedule task').click()
    await expect(projectName).toHaveText('Studio')
    await dialog.getByLabel('Task name').fill('Studio reminder')
    await dialog.getByLabel('Reminder text').fill('Review the final proofs.')
    await within('Schedule task').click()
    await expect(within('Run now')).toBeVisible()
    await within('Close dialog').click()
    await tab('Workflows').click()
    await row('Studio reminder').click()
    await expect(dialog.getByText('Review the final proofs.')).toBeVisible()
    await expect(dialog.locator('details[open] summary')).toContainText('Task and results (0)')
    await within('Lock').click()
    await expect(page.getByText('Review the final proofs.')).toHaveCount(0)
    await expect(row('Studio reminder')).toHaveCount(0)
    await within('Close dialog').click()
    await button('New chat').click()
    await expect(button('Project')).toContainText('My workspace')
    await expect(page.getByRole('tabpanel')).not.toContainText('My unsent draft')
    await expect(page.getByRole('tabpanel')).not.toContainText('Launch notes')
    await tab('Files').click()
    await expect(row('Brief.txt')).toHaveCount(0)
    await button('Chats').click()
    await button('Draft · Private').click()
    await expect(input).toHaveValue('My unsent draft')
    expect(unexpected).toEqual([])
  } finally {child.kill('SIGTERM')}
})
