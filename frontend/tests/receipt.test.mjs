import test from 'node:test'
import assert from 'node:assert/strict'
import { extractReceiptFields, formatPolicyBillText, recognizeReceiptImage } from '../src/receipts/ocr.mjs'
import { validateProfileImage, validateReceiptFile } from '../src/receipts/fileValidation.mjs'

test('accepts text and image formats only with matching MIME and configured size limits',()=>{
 assert.equal(validateReceiptFile({name:'bill.TXT',type:'text/plain',size:3}).kind,'text')
 assert.equal(validateReceiptFile({name:'receipt.jpg',type:'image/jpeg',size:10}).kind,'image')
 assert.equal(validateReceiptFile({name:'receipt.png',type:'image/png',size:10}).kind,'image')
 assert.equal(validateReceiptFile({name:'receipt.png',type:'image/jpeg',size:10}).valid,false)
 assert.equal(validateReceiptFile({name:'receipt.pdf',type:'application/pdf',size:10}).valid,false)
 assert.equal(validateReceiptFile({name:'empty.txt',type:'text/plain',size:0}).valid,false)
 assert.equal(validateReceiptFile({name:'large.png',type:'image/png',size:10*1024*1024+1}).valid,false)
 assert.equal(validateProfileImage({name:'avatar.jpg',type:'image/jpeg',size:2*1024*1024+1}).valid,false)
 assert.equal(validateProfileImage({name:'avatar.png',type:'image/png',size:100}).valid,true)
})

test('OCR uses worker output and reports progress, then terminates worker',async()=>{
 let ended=false, progress
 const outcome=await recognizeReceiptImage(new Blob(['image']),{onProgress:value=>progress=value,workerFactory:async(_lang,_oem,options)=>{
   options.logger({progress:.8})
   return {recognize:async()=>({data:{text:'VENDOR: Cafe\nINVOICE: I-1\nDATE: 2026-05-01\nAMOUNT: 22.50',confidence:94,blocks:[{paragraphs:[{lines:[
     {text:'VENDOR: Cafe',confidence:96},{text:'INVOICE: I-1',confidence:95},{text:'DATE: 2026-05-01',confidence:97},{text:'AMOUNT: 22.50',confidence:94},
   ]}]}]}}),terminate:async()=>{ended=true}}
 }})
 assert.equal(outcome.text,'VENDOR: Cafe\nINVOICE: I-1\nDATE: 2026-05-01\nAMOUNT: 22.50');assert.equal(progress,80);assert.equal(ended,true)
 const extracted=extractReceiptFields(outcome.lines)
 assert.deepEqual(extracted.values,{vendor:'Cafe',invoice_number:'I-1',bill_date:'2026-05-01',amount:'22.50'})
 assert.ok(extracted.review.filter(field=>field.field!=='category').every(field=>field.status==='accepted'))
 assert.equal(extracted.review.find(field=>field.field==='category').status,'missing')
})

test('extracts merchant, invoice, month-name date and payable total and suggests meal without silently selecting it',()=>{
 const lines=[
  {text:'*** ☕ ***',confidence:88},
  {text:'Riverside Café',confidence:97},
  {text:'GOOD FOOD • GOOD MOOD',confidence:95},
  {text:'123 Business Park, New York, NY 10001',confidence:96},
  {text:'Tel: (555) 123-4567',confidence:96},
  {text:'Invoice No: GLC-2026-1042',confidence:98},
  {text:'Date: Dec 14, 2026 Time: 12:30 PM',confidence:91},
  {text:'Caesar Salad 14.00',confidence:95},
  {text:'Grilled Chicken Sandwich 16.00',confidence:95},
  {text:'Iced Tea 3.00',confidence:94},
  {text:'Chocolate Cake 7.00',confidence:95},
  {text:'Subtotal: 40.00',confidence:97},
  {text:'Tax (8%): 3.20',confidence:92},
  {text:'Total: ₹ 43.20',confidence:96},
 ]
 const extracted=extractReceiptFields(lines)
 assert.deepEqual(extracted.values,{vendor:'Riverside Café',invoice_number:'GLC-2026-1042',bill_date:'2026-12-14',amount:'43.20'})
 const category=extracted.review.find(item=>item.field==='category')
 assert.equal(category.status,'suggested')
 assert.equal(category.candidate,'meal')
 assert.match(category.message,/Confirm Meal/)
 const policyText=formatPolicyBillText(lines.map(line=>line.text).join('\n'),extracted.values)
 assert.match(policyText,/^VENDOR: Riverside Café\nDATE: 2026-12-14\nINVOICE: GLC-2026-1042\nAMOUNT: 43\.20/m)
 assert.doesNotMatch(policyText,/CATEGORY:/)
})

test('merchant header scoring ignores slogans, phone and address lines when a plausible merchant name is present',()=>{
 const extracted=extractReceiptFields([
  {text:'GOOD FOOD • GOOD MOOD',confidence:99},
  {text:'Riverside Cafe',confidence:89},
  {text:'123 Main Street',confidence:99},
  {text:'Phone 555 123 4567',confidence:99},
 ])
 assert.equal(extracted.values.vendor,'Riverside Cafe')
})

test('total extraction accepts payable labels, rupee formats and OCR spacing while preferring payable total',()=>{
 for (const [receiptLine, expected] of [
  ['Total: ₹43.20','43.20'],
  ['Grand Total ₹ 43.20','43.20'],
  ['Total 43.20','43.20'],
  ['Total : ₹ 43 . 20','43.20'],
  ['Total Payable: INR 1,243.20','1243.20'],
  ['Amount Paid: Rs. 43.20','43.20'],
  ['Net Amount: $43.20','43.20'],
  ['Final Amount ¥ 43.20','43.20'],
  ['Final Amount: €43.20','43.20'],
 ]) {
  const extracted=extractReceiptFields([
   {text:'Subtotal: 40.00',confidence:99},
   {text:'Tax: 3.20',confidence:99},
   {text:receiptLine,confidence:99},
  ])
  assert.equal(extracted.values.amount,expected,receiptLine)
 }
})

test('payable totals follow the configured OCR confidence threshold and weak reads remain manual',()=>{
 const likely=extractReceiptFields([{text:'Grand Total ₹43.20',confidence:88}])
 assert.equal(likely.values.amount,'43.20')
 const weak=extractReceiptFields([{text:'Grand Total ₹43.20',confidence:87}])
 assert.equal(weak.values.amount,undefined)
 assert.equal(weak.review.find(item=>item.field==='amount').status,'uncertain')
 assert.match(weak.review.find(item=>item.field==='amount').message,/87% confidence/)
})

test('food evidence suggests Meal but explicit categories remain the only OCR-populated category',()=>{
 const suggested=extractReceiptFields([{text:'Chicken Sandwich 12.00',confidence:96}])
 assert.equal(suggested.values.category,undefined)
 assert.equal(suggested.review.find(item=>item.field==='category').candidate,'meal')
 const explicit=extractReceiptFields([{text:'CATEGORY: hotel',confidence:99},{text:'Chicken Sandwich 12.00',confidence:96}])
 assert.equal(explicit.values.category,'hotel')
 assert.equal(explicit.review.find(item=>item.field==='category').status,'accepted')
})

test('parses unambiguous numeric dates but leaves ambiguous numeric dates for manual review',()=>{
 const valid=extractReceiptFields([{text:'DATE: 14/12/2026',confidence:99}])
 assert.equal(valid.values.bill_date,'2026-12-14')
 const ambiguous=extractReceiptFields([{text:'DATE: 04/05/2026',confidence:99}])
 assert.equal(ambiguous.values.bill_date,undefined)
 assert.equal(ambiguous.review.find(item=>item.field==='bill_date').status,'uncertain')
})

test('OCR marks low confidence, malformed and missing fields for manual review without inventing values',()=>{
 const out=extractReceiptFields([{text:'VENDOR: Cafe',confidence:50},{text:'DATE: 2026-02-30',confidence:99},{text:'AMOUNT: xx',confidence:99}])
 assert.deepEqual(out.values,{})
 assert.equal(out.review.find(x=>x.field==='invoice_number').status,'missing')
 assert.equal(out.review.find(x=>x.field==='vendor').status,'uncertain')
 assert.equal(out.review.find(x=>x.field==='bill_date').status,'uncertain')
})

test('OCR no-text and failure states are safe and always terminate a worker',async()=>{
 let ended=false
 await assert.rejects(recognizeReceiptImage('img',{workerFactory:async()=>({recognize:async()=>({data:{text:'  '}}),terminate:async()=>{ended=true}})}),/No text could be read/)
 assert.equal(ended,true)
 await assert.rejects(recognizeReceiptImage('img',{workerFactory:async()=>{throw new Error('sensitive internals')}}),/OCR could not process/)
})
