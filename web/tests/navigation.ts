import { type Page } from '@playwright/test'

const button = (page:Page,name:string) => page.getByRole('button',{name,exact:true})

export async function fromLibrary(page:Page, item:string) {
  const library=button(page,'Library')
  const sidebar=button(page,'Open sidebar')
  await library.or(sidebar).first().waitFor()
  if (!await library.isVisible()) await sidebar.click()
  await library.click()
  await button(page,item).click()
}

export async function fromComposer(page:Page, item:string) {
  await button(page,'Add files and tools').click()
  await button(page,item).click()
}

export async function recentChats(page:Page) {
  await button(page,'Chats').click()
  const chats=page.getByLabel('Chats in this tab',{exact:true})
  await chats.waitFor()
  return chats
}
