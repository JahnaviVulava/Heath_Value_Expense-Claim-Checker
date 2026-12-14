import test from 'node:test'
import assert from 'node:assert/strict'
import { extractReceiptFields, recognizeReceiptImage } from '../src/receipts/ocr.mjs'
import { validateProfileImage, validateReceiptFile } from '../src/receipts/fileValidation.mjs'

test('accepts text and image formats only with matching MIME and configured size limits',()=>{
 assert.equal(validateReceiptFile({name:'bill.TXT',type:'text/plain',size:3}).kind,'text')
 assert.equal(validateReceiptFile({name:'receipt.jpg',type:'image/jpeg',size:10}).kind,'image')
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
 assert.deepEqual(extracted.values,{vendor:'Cafe',invoice_number:'I-1',bill_date:'2026-05-01',amount:'22.5'})
 assert.ok(extracted.review.every(field=>field.status==='accepted'))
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
