import assert from 'node:assert/strict'
import test from 'node:test'
import {toolNumber} from '../src/agentToolNumber.ts'

const value=(tool,fields={})=>({tool,call:{tool,...fields}})
const sheets=value('compare_sheets',{key:'Item',value:'Cost',sheet:'A',other_sheet:'B'})
const result=title=>title+'\nEarlier · A · 4,800 → Revised · B · 5,340\n2 changed, added or removed · 1 unchanged\nItem · Net change +999\n\nSource · old.csv · A · new.csv · B'

test('sheet decisions use the signed change, preserving decimal precision and ignoring row values',()=>{
  const delta=text=>toolNumber(sheets,result('Cost by Item · Net change '+text))
  assert.equal(delta('+540 (+11.25%)'),'+540')
  assert.equal(delta('-1,005.20 (-20.94%) EUR'),'-1005.20')
  assert.equal(delta('+0.00000001 $'),'+0.00000001')
  assert.equal(delta('+123,456,789,123,456,789.99999999'),'+123456789123456789.99999999')
  for (const bad of ['+123,45','+2.123456789','+54.00 or +42','unknown','+50%','+1e4','540'])
    assert.equal(delta(bad),undefined)
})

test('sheet headings must match the approval, even with embedded metrics and regex characters',()=>{
  const key='Item · Net change +123 (+30.00%) [*]'
  const payload=result('Cost by '+key+' · Net change -9 EUR')
  const exact=value('compare_sheets',{...sheets.call,key})
  assert.equal(toolNumber(exact,payload),'-9')
  assert.equal(toolNumber(sheets,payload),undefined)
  assert.equal(toolNumber(exact,'Invalid sheet.\n'+payload),undefined)
  assert.equal(toolNumber(exact,'Invalid sheet.\nSource · '+payload),undefined)
  assert.equal(toolNumber(exact,payload.replace('Earlier · A','Earlier · B')),undefined)
  assert.equal(toolNumber({...exact,tool:'find_passages'},payload),undefined)
  assert.equal(toolNumber(value('find_passages'),payload),undefined)
  assert.equal(toolNumber({tool:'compare_sheets'},payload),undefined)
})

test('weekday counts require the approved interval and the exact local response format',()=>{
  const dates=value('count_weekdays',{start:'2027-03-01',end:'2027-03-31'})
  const text='23 weekdays · 31 calendar days\n2027-03-01 through 2027-03-31, inclusive. Holidays are not checked.'
  assert.equal(toolNumber(dates,text),'23')
  assert.equal(toolNumber(dates,text.replace('23 weekdays','1,023 weekdays')),'1023')
  assert.equal(toolNumber(dates,text.replace('2027-03-31','2027-03-29')),undefined)
  assert.equal(toolNumber(dates,'See\n'+text),undefined)
  assert.equal(toolNumber(dates,text+'\nSource · something'),undefined)
  assert.equal(toolNumber(value('mail_summary'),text),undefined)
})
