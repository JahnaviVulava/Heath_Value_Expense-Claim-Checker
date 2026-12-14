import { test, expect, type Page } from '@playwright/test'

const browserErrors = new WeakMap<Page,string[]>()
test.beforeEach(async({page})=>{
  const errors:string[]=[];browserErrors.set(page,errors)
  page.on('pageerror',error=>errors.push(error.message))
  page.on('console',message=>{if(message.type()==='error'&&!message.text().includes('responded with a status of 503'))errors.push(message.text())})
})
test.afterEach(async({page})=>expect(browserErrors.get(page)).toEqual([]))

async function receiptPng(page: Page) {
  const base64 = await page.evaluate(async () => {
    const canvas = document.createElement('canvas'); canvas.width = 1200; canvas.height = 460
    const context = canvas.getContext('2d')!; context.fillStyle = 'white'; context.fillRect(0,0,1200,460)
    context.fillStyle = '#111'; context.font = 'bold 54px Arial'
    ;['VENDOR: City Cafe','INVOICE: E2E-INV-01','DATE: 2026-05-10','AMOUNT: 245.00'].forEach((line,index)=>context.fillText(line,40,90+index*90))
    return (await new Promise<Blob>((resolve,reject)=>canvas.toBlob(blob=>blob?resolve(blob):reject(new Error('Could not create synthetic test receipt')),'image/png'))).arrayBuffer().then(buffer=>btoa(String.fromCharCode(...new Uint8Array(buffer))))
  })
  return Buffer.from(base64,'base64')
}

async function fillRequiredClaim(page: Page, id: string) {
  await page.locator('#claim_id').fill(id)
  await page.locator('#employee_id').fill('EMP-E2E')
  await page.locator('#trip_purpose').fill('Synthetic browser test')
  await page.locator('#travel_start').fill('2026-05-10')
  await page.locator('#travel_end').fill('2026-05-10')
  await page.locator('#vendor').fill('City Cafe')
  await page.locator('#bill_date').fill('2026-05-10')
  await page.locator('#invoice_number').fill('E2E-INV-01')
  await page.locator('#amount').fill('245.00')
  await page.locator('#category').selectOption('meal')
}

test('navigates all pages and remains within desktop, tablet, and mobile viewports',async({page})=>{
  await page.goto('/')
  await expect(page.getByRole('heading',{name:'Dashboard'})).toBeVisible()
  for(const label of ['Submit Claim','Claim History','About','Dashboard']){
    await page.getByRole('button',{name:label,exact:true}).click()
    await expect(page.getByRole('heading',{name:label==='Submit Claim'?'Submit a claim':label==='Claim History'?'Claim history':label})).toBeVisible()
  }
  for(const [width,height] of [[1440,900],[800,900],[390,844]]){
    await page.setViewportSize({width,height})
    if(width===390){await page.getByRole('button',{name:'Open navigation'}).click();await expect(page.getByRole('navigation',{name:'Main navigation'})).toBeVisible();await page.getByRole('button',{name:'About',exact:true}).click();await expect(page.getByRole('heading',{name:'About'})).toBeVisible()}
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true)
  }
})

test('TXT receipt is reviewed, actual API decision appears in local history and dashboard counts',async({page})=>{
  await page.goto('/');await page.getByRole('button',{name:'Submit Claim',exact:true}).click()
  await page.getByRole('button',{name:'Check claim'}).click()
  await expect(page.getByRole('alert')).toContainText('correct the highlighted fields')
  await fillRequiredClaim(page,'E2E-TXT-01')
  await page.getByLabel('Choose bill text or receipt').setInputFiles({name:'bill.txt',mimeType:'text/plain',buffer:Buffer.from('VENDOR: City Cafe\nDATE: 2026-05-10\nINVOICE: E2E-INV-01\nAMOUNT: 245.00\nCATEGORY: meal')})
  await expect(page.getByRole('status')).toContainText('bill.txt loaded')
  await expect(page.locator('#bill_text')).toContainText('VENDOR: City Cafe')
  await page.getByRole('button',{name:'Check claim'}).click()
  await expect(page.getByRole('heading',{name:'Claim result'})).toBeVisible()
  await expect(page.getByText(/APPROVE|REJECT|NEEDS INFORMATION/).first()).toBeVisible()
  await page.getByRole('button',{name:'Claim History',exact:true}).click()
  await expect(page.getByText('E2E-TXT-01')).toBeVisible()
  await page.getByRole('button',{name:'Dashboard',exact:true}).click()
  await expect(page.getByText('1',{exact:true}).first()).toBeVisible()
  await page.getByRole('button',{name:'Claim History',exact:true}).click()
  await page.getByRole('button',{name:'Clear local history'}).click()
  await expect(page.getByText('E2E-TXT-01')).toHaveCount(0)
  await expect(page.getByRole('heading',{name:'No saved claim checks'})).toBeVisible()
})

test('image OCR extracts text for review, edited values are sent to the actual API',async({page})=>{
  await page.goto('/');await page.getByRole('button',{name:'Submit Claim',exact:true}).click()
  await fillRequiredClaim(page,'E2E-OCR-01')
  await page.getByLabel('Choose bill text or receipt').setInputFiles({name:'receipt.png',mimeType:'image/png',buffer:await receiptPng(page)})
  await expect(page.getByRole('status').filter({hasText:'Extracting text'})).toBeVisible({timeout:20_000})
  await expect(page.locator('#bill_text')).toContainText('VENDOR:',{timeout:90_000})
  await page.locator('#vendor').fill('City Cafe Corrected')
  await page.locator('#bill_text').fill('VENDOR: City Cafe Corrected\nDATE: 2026-05-10\nINVOICE: E2E-INV-01\nAMOUNT: 245.00\nCATEGORY: meal')
  await page.getByRole('button',{name:'Check claim'}).click()
  await expect(page.getByRole('heading',{name:'Claim result'})).toBeVisible()
  await page.getByRole('button',{name:'Claim History',exact:true}).click()
  await expect(page.getByText('E2E-OCR-01')).toBeVisible()
})

test('rejects invalid receipt files and stores, reloads, changes and removes a local profile photo',async({page})=>{
  await page.goto('/')
  await page.getByRole('button',{name:'Submit Claim',exact:true}).click()
  await page.getByLabel('Choose bill text or receipt').setInputFiles({name:'not-supported.pdf',mimeType:'application/pdf',buffer:Buffer.from('not a receipt')})
  await expect(page.getByRole('alert')).toContainText('Choose a TXT, JPG, JPEG, or PNG')
  const profile=page.getByRole('button',{name:'Profile photo options'})
  await profile.click()
  const upload=page.getByLabel('Choose profile photo')
  await upload.setInputFiles({name:'profile.png',mimeType:'image/png',buffer:await receiptPng(page)})
  await expect(page.getByAltText('Local profile')).toBeVisible()
  await page.reload();await expect(page.getByAltText('Local profile')).toBeVisible()
  await page.getByRole('button',{name:'Profile photo options'}).click()
  await page.getByRole('button',{name:'Change photo'}).click()
  await page.getByLabel('Choose profile photo').setInputFiles({name:'new-profile.png',mimeType:'image/png',buffer:await receiptPng(page)})
  await expect(page.getByAltText('Local profile')).toBeVisible()
  await page.getByRole('button',{name:'Profile photo options'}).click()
  await page.getByRole('button',{name:'Remove photo'}).click()
  await expect(page.getByAltText('Local profile')).toHaveCount(0)
})

test('shows a safe API error message on service unavailability',async({page})=>{
  await page.route('**/claims/check',route=>route.fulfill({status:503,body:'private database diagnostic'}))
  await page.goto('/');await page.getByRole('button',{name:'Submit Claim',exact:true}).click()
  await fillRequiredClaim(page,'E2E-ERROR-01');await page.locator('#bill_text').fill('VENDOR: City Cafe\nDATE: 2026-05-10\nINVOICE: E2E-INV-01\nAMOUNT: 245.00\nCATEGORY: meal')
  await page.getByRole('button',{name:'Check claim'}).click()
  await expect(page.getByRole('alert')).toContainText('temporarily unavailable')
  await expect(page.getByRole('alert')).not.toContainText('private database diagnostic')
})
