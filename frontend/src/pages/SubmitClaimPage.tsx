import { useRef, useState, type ChangeEvent, type FormEvent } from 'react'
import { AlertCircle, CheckCircle2, FileImage, LoaderCircle, Upload, X } from 'lucide-react'
import { PageHeader } from '../components/PageHeader'
import { appConfig } from '../config'
import { checkClaim } from '../api/client.mjs'
import { extractReceiptFields, recognizeReceiptImage } from '../receipts/ocr.mjs'
import { validateReceiptFile } from '../receipts/fileValidation.mjs'
import { initialClaimForm, type ClaimFormValues, type ClaimInput, type ClaimResult } from '../types'
import { validateClaim, type FormErrors } from '../validation.mjs'

type Props = { onResult: (result: ClaimResult, claim: ClaimInput) => void }
const fieldNames: (keyof ClaimFormValues)[] = ['claim_id','employee_id','employee_grade','trip_purpose','travel_start','travel_end','vendor','bill_date','invoice_number','amount','category','bill_text']

export function SubmitClaimPage({ onResult }: Props) {
  const [values, setValues] = useState<ClaimFormValues>(initialClaimForm)
  const [errors, setErrors] = useState<FormErrors>({})
  const [fileName, setFileName] = useState('')
  const [preview, setPreview] = useState('')
  const [review, setReview] = useState<{field:string; status:string; message:string; confidence?:number}[]>([])
  const [ocrProgress, setOcrProgress] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const fileRef = useRef<HTMLInputElement>(null)

  const update = (name: keyof ClaimFormValues, value: string) => {
    setValues((current) => ({ ...current, [name]: value }))
    setErrors((current) => ({ ...current, [name]: undefined }))
    setError(''); setNotice('')
  }
  const chooseFile = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.currentTarget.files?.[0]
    if (!file) return
    const valid = validateReceiptFile(file)
    if (!valid.valid) { setError(valid.error || 'The selected file is not supported.'); event.currentTarget.value = ''; return }
    if (preview) URL.revokeObjectURL(preview)
    setError(''); setNotice(''); setReview([]); setPreview(''); setFileName('')
    update('bill_text','')
    setFileName(file.name)
    if (valid.kind === 'text') {
      try {
        const text = await file.text()
        if (!text.trim()) throw new Error('The selected text file is empty.')
        update('bill_text', text); setFileName(file.name); setNotice(`${file.name} loaded. Review the bill text before submitting.`)
      } catch (reason) { setError(reason instanceof Error ? reason.message : 'The text file could not be read.') }
      return
    }
    const objectUrl = URL.createObjectURL(file)
    setPreview(objectUrl); setOcrProgress(0)
    try {
      const recognized = await recognizeReceiptImage(file, { onProgress: setOcrProgress })
      update('bill_text', recognized.text)
      const extraction = extractReceiptFields(recognized.lines)
      setReview(extraction.review)
      for (const [field, value] of Object.entries(extraction.values)) {
        if (fieldNames.includes(field as keyof ClaimFormValues)) update(field as keyof ClaimFormValues, String(value))
      }
      setNotice('OCR text is ready. Review and correct all extracted fields before submitting.')
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'OCR could not process this image.') }
    finally { setOcrProgress(null) }
  }
  const removeFile = () => {
    if (preview) URL.revokeObjectURL(preview)
    setPreview(''); setFileName(''); setReview([]); setOcrProgress(null)
    if (fileRef.current) fileRef.current.value = ''
  }
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault(); setError(''); setNotice('')
    const nextErrors = validateClaim(values)
    setErrors(nextErrors)
    if (Object.keys(nextErrors).length) { setError('Please correct the highlighted fields.'); return }
    if (!appConfig.apiBaseUrl) { setError('The claim API is not configured. Set VITE_API_BASE_URL and rebuild the frontend.'); return }
    const payload: ClaimInput = {
      claim_id: values.claim_id.trim(), employee_id: values.employee_id.trim(), employee_grade: values.employee_grade.trim() || 'standard',
      trip_purpose: values.trip_purpose.trim(), travel_start: values.travel_start, travel_end: values.travel_end,
      vendor: values.vendor.trim(), bill_date: values.bill_date, invoice_number: values.invoice_number.trim(),
      amount: Number(values.amount), category: values.category, bill_text: values.bill_text,
    }
    setBusy(true)
    try { const result = await checkClaim(payload, { baseUrl: appConfig.apiBaseUrl }); onResult(result, payload) }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'The claim could not be checked.') }
    finally { setBusy(false) }
  }
  const reset = () => { if (preview) URL.revokeObjectURL(preview); setValues(initialClaimForm); setErrors({}); setFileName(''); setPreview(''); setReview([]); setError(''); setNotice(''); if (fileRef.current) fileRef.current.value = '' }
  return <>
    <PageHeader title="Submit a claim" subtitle="Enter claim details and review the bill text or receipt extraction" />
    <div className="mx-auto max-w-5xl">
      <div className="mb-5 flex gap-3 rounded-xl border border-blue-200 bg-blue-50 p-4 text-sm text-blue-900"><AlertCircle size={18} className="mt-0.5 shrink-0"/><p>Receipt OCR runs in this browser. The image is not uploaded; only the reviewed bill text and claim fields are sent to the claim API. OCR is text extraction only and does not make policy decisions.</p></div>
      <form onSubmit={submit} noValidate className="panel-card p-5 sm:p-7">
        <section><h2 className="section-title">Claim information</h2><p className="section-description">Fields marked * are required by the form. Grade is optional and defaults to standard.</p>
          <div className="mt-5 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
            <Field label="Claim ID" name="claim_id" value={values.claim_id} error={errors.claim_id} update={update}/><Field label="Employee ID" name="employee_id" value={values.employee_id} error={errors.employee_id} update={update}/><Field label="Employee grade" name="employee_grade" value={values.employee_grade} update={update} required={false}/>
            <div className="sm:col-span-2 lg:col-span-3"><Field label="Business purpose" name="trip_purpose" value={values.trip_purpose} error={errors.trip_purpose} update={update}/></div>
          </div>
        </section>
        <section className="mt-8 border-t border-slate-100 pt-7"><h2 className="section-title">Travel and expense</h2>
          <div className="mt-5 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
            <Field label="Travel start" name="travel_start" type="date" value={values.travel_start} error={errors.travel_start} update={update}/><Field label="Travel end" name="travel_end" type="date" value={values.travel_end} error={errors.travel_end} update={update}/><Field label="Bill date" name="bill_date" type="date" value={values.bill_date} error={errors.bill_date} update={update}/><Field label="Vendor" name="vendor" value={values.vendor} error={errors.vendor} update={update}/><Field label="Invoice number" name="invoice_number" value={values.invoice_number} error={errors.invoice_number} update={update}/><Field label="Amount (₹)" name="amount" type="number" value={values.amount} error={errors.amount} update={update} min="0" step="0.01"/>
            <div><label htmlFor="category" className="field-label">Expense category</label><select id="category" value={values.category} aria-invalid={Boolean(errors.category)} onChange={e=>update('category',e.target.value)} className="field-control"><option value="">Select a category</option>{['meal','hotel','cab','flight','train','other'].map(x=><option key={x} value={x}>{x[0].toUpperCase()+x.slice(1)}</option>)}</select><FieldError error={errors.category}/></div>
          </div>
        </section>
        <section className="mt-8 border-t border-slate-100 pt-7"><div className="flex flex-wrap items-end justify-between gap-3"><div><h2 className="section-title">Bill text and receipt</h2><p className="section-description">Supported: TXT, JPG, JPEG and PNG. Review all extracted text before sending.</p></div><button type="button" onClick={()=>fileRef.current?.click()} disabled={ocrProgress!==null} className="secondary-button"><Upload size={16}/>Choose bill or receipt</button><input ref={fileRef} type="file" accept=".txt,.jpg,.jpeg,.png,text/plain,image/jpeg,image/png" className="sr-only" onChange={chooseFile} aria-label="Choose bill text or receipt"/></div>
          {fileName&&<div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 p-3 text-sm"><span className="flex items-center gap-2"><FileImage size={17}/>{fileName}</span><button type="button" className="text-rose-700" onClick={removeFile}><X size={16}/>Remove</button></div>}
          {preview&&<img src={preview} alt="Selected receipt preview" className="mt-4 max-h-72 max-w-full rounded-xl border border-slate-200 object-contain"/>}
          {ocrProgress!==null&&<div className="mt-4" role="status"><p className="text-sm text-slate-600">Extracting text… {ocrProgress}%</p><progress className="mt-2 w-full" max="100" value={ocrProgress}/></div>}
          {review.length>0&&<div className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-4"><h3 className="text-sm font-bold text-amber-950">Review extracted fields</h3><ul className="mt-2 space-y-1 text-sm text-amber-900">{review.map(item=><li key={item.field}>{item.status==='accepted'?'Extracted':'Manual review'} · {item.field.replace(/_/g,' ')}: {item.status==='accepted'?`confidence ${Math.round(item.confidence||0)}%`:item.message}</li>)}</ul></div>}
          <label htmlFor="bill_text" className="field-label mt-5">Bill content</label><textarea id="bill_text" value={values.bill_text} onChange={e=>update('bill_text',e.target.value)} rows={8} aria-invalid={Boolean(errors.bill_text)} className="field-control min-h-40 resize-y font-mono text-sm" placeholder="Paste text, load a .txt file, or review OCR text"/><FieldError error={errors.bill_text}/>
        </section>
        {error&&<div role="alert" className="mt-6 rounded-lg bg-rose-50 px-4 py-3 text-sm text-rose-800">{error}</div>}{notice&&<div role="status" className="mt-6 flex gap-2 rounded-lg bg-emerald-50 px-4 py-3 text-sm text-emerald-800"><CheckCircle2 size={17}/>{notice}</div>}
        <div className="mt-7 flex flex-col-reverse justify-end gap-3 border-t border-slate-100 pt-6 sm:flex-row"><button type="button" disabled={busy||ocrProgress!==null} onClick={reset} className="secondary-button">Reset form</button><button type="submit" disabled={busy||ocrProgress!==null} className="primary-button">{busy?<><LoaderCircle className="animate-spin" size={17}/>Checking claim…</>:'Check claim'}</button></div>
      </form>
    </div>
  </>
}

function Field({label,name,value,update,error,type='text',min,step,required=true}: {label:string;name:keyof ClaimFormValues;value:string;update:(name:keyof ClaimFormValues,value:string)=>void;error?:string;type?:string;min?:string;step?:string;required?:boolean}) { return <div><label htmlFor={name} className="field-label">{label}{required&&<span className="ml-1 text-rose-600" aria-hidden="true">*</span>}</label><input id={name} type={type} value={value} min={min} step={step} required={required} aria-invalid={Boolean(error)} aria-describedby={error?`${name}-error`:undefined} onChange={e=>update(name,e.target.value)} className={`field-control ${error?'border-rose-400':''}`}/><FieldError error={error} id={`${name}-error`}/></div> }
function FieldError({error,id}: {error?:string;id?:string}) { return error?<p id={id} className="mt-1.5 text-xs text-rose-600">{error}</p>:null }
