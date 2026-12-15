import { useEffect, useRef, useState, type ChangeEvent, type DragEvent, type FormEvent } from 'react'
import { AlertCircle, CheckCircle2, FileImage, LoaderCircle, Upload, X } from 'lucide-react'
import { PageHeader } from '../components/PageHeader'
import { appConfig } from '../config'
import { extractReceiptFields, formatPolicyBillText, recognizeReceiptImage } from '../receipts/ocr.mjs'
import { validateReceiptFile } from '../receipts/fileValidation.mjs'
import { clearPendingSubmissionId, generateClaimId, getPendingSubmissionId, setPendingSubmissionId } from '../storage/claimHistory.mjs'
import { initialClaimForm, type ClaimFormValues, type ClaimInput, type ClaimResult } from '../types'
import { validateClaim, type FormErrors } from '../validation.mjs'

type Props = { onResult: (result: ClaimResult, claim: ClaimInput) => void; onSubmit?: (claim: ClaimInput) => Promise<ClaimResult>; employeeId?: string; membershipId?: string }
type ReviewItem = { field: string; status: string; message: string; confidence?: number; candidate?: string }
type FormField = keyof ClaimFormValues
const claimFields: FormField[] = ['employee_id', 'employee_grade', 'trip_purpose', 'travel_start', 'travel_end', 'vendor', 'bill_date', 'invoice_number', 'amount', 'category', 'bill_text']

export function SubmitClaimPage({ onResult, onSubmit, employeeId, membershipId }: Props) {
  const [recoveredPending, setRecoveredPending] = useState(() => Boolean(getPendingSubmissionId(membershipId)))
  const [values, setValues] = useState<ClaimFormValues>(() => ({ ...initialClaimForm, employee_id: employeeId || '', claim_id: getPendingSubmissionId(membershipId) || generateClaimId(undefined, new Date(), membershipId) }))
  const valuesRef = useRef(values)
  const autoFilledRef = useRef<Partial<Record<FormField, string>>>({})
  const autoBillTextRef = useRef('')
  const extractedValuesRef = useRef<Record<string, string>>({})
  const [errors, setErrors] = useState<FormErrors>({})
  const [fileName, setFileName] = useState('')
  const [preview, setPreview] = useState('')
  const [review, setReview] = useState<ReviewItem[]>([])
  const [recognizedText, setRecognizedText] = useState('')
  const [ocrProgress, setOcrProgress] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  const [dragging, setDragging] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [finalReview, setFinalReview] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)

  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview) }, [preview])

  const update = (name: FormField, value: string) => {
    const next = { ...valuesRef.current, [name]: value }
    valuesRef.current = next
    setValues(next)
    setErrors((current) => ({ ...current, [name]: undefined }))
    setError('')
    setNotice('')
    setReview((current) => current.map((item) => {
      if (item.field !== name || !item.candidate) return item
      if (item.status === 'suggested' && name === 'category') {
        const matches = value.trim() !== '' && compareField(name, value) === compareField(name, item.candidate || '')
        return { ...item, status: matches ? 'confirmed' : value.trim() ? 'conflict' : 'suggested', message: matches ? 'Meal suggestion confirmed. You can still change the category above.' : value.trim() ? `Receipt suggests Meal, while the claim form says ${titleCase(value)}. Review both values.` : item.message }
      }
      if (['uncertain', 'matched', 'conflict', 'confirmed'].includes(item.status)) {
        const matches = value.trim() !== '' && compareField(name, value) === compareField(name, item.candidate)
        return { ...item, status: matches ? 'confirmed' : value.trim() ? 'conflict' : 'uncertain', message: matches ? `You confirmed “${item.candidate}” in the form.` : value.trim() ? conflictMessage(name, item.candidate, value) : item.message }
      }
      return item
    }))
  }

  const clearReceipt = () => {
    const next = { ...valuesRef.current }
    for (const [field, filled] of Object.entries(autoFilledRef.current) as [FormField, string][]) {
      if (next[field] === filled) next[field] = ''
    }
    if (autoBillTextRef.current && next.bill_text === autoBillTextRef.current) next.bill_text = ''
    valuesRef.current = next
    setValues(next)
    autoFilledRef.current = {}
    autoBillTextRef.current = ''
    extractedValuesRef.current = {}
    setFileName('')
    setPreview('')
    setReview([])
    setRecognizedText('')
    setOcrProgress(null)
    setError('')
    setNotice('')
    if (fileRef.current) fileRef.current.value = ''
  }

  const applyExtraction = (rawText: string, lines: { text: string; confidence?: number }[]) => {
    const extraction = extractReceiptFields(lines)
    const policyText = formatPolicyBillText(rawText, extraction.values)
    const next = { ...valuesRef.current, bill_text: policyText }
    autoBillTextRef.current = policyText
    extractedValuesRef.current = extraction.values
    autoFilledRef.current = {}
    for (const [fieldName, candidate] of Object.entries(extraction.values)) {
      if (!claimFields.includes(fieldName as FormField)) continue
      const field = fieldName as FormField
      if (!valuesRef.current[field].trim()) {
        next[field] = candidate
        autoFilledRef.current[field] = candidate
      }
    }
    valuesRef.current = next
    setValues(next)
    setRecognizedText(rawText)
    setReview(extraction.review.map((item) => {
      const field = item.field as FormField
      const candidate = extraction.values[field]
      const entered = valuesRef.current[field]?.trim()
      if (item.status === 'suggested') {
        return entered ? { ...item, message: `${item.message} Existing category “${titleCase(entered)}” was kept unchanged.` } : item
      }
      if (!candidate) {
        if (!item.candidate || !entered) return item
        return { ...item, message: `${item.message} The claim form currently says ${displayFieldValue(field, entered)}; compare both values.` }
      }
      if (!entered || item.status === 'uncertain') return item
      const matches = compareField(field, entered) === compareField(field, String(candidate))
      return { ...item, status: matches ? 'matched' : 'conflict', message: matches
        ? `Receipt reads “${candidate}”; this matches the value already entered.`
        : conflictMessage(field, String(candidate), entered) }
    }))
    setNotice('Receipt text is ready. Review extracted fields, candidates and any differences before continuing.')
  }

  const processFile = async (file?: File) => {
    if (!file) return
    const valid = validateReceiptFile(file)
    if (!valid.valid) {
      setError(valid.error || 'Choose a TXT, JPG, JPEG, or PNG receipt.')
      return
    }
    clearReceipt()
    setFileName(file.name)
    setFinalReview(false)
    if (valid.kind === 'text') {
      try {
        const text = await file.text()
        if (!text.trim()) throw new Error('The selected text file is empty.')
        applyExtraction(text, text.split(/\r?\n/).filter(Boolean).map((line) => ({ text: line, confidence: 100 })))
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : 'The text file could not be read.')
      }
      return
    }
    const objectUrl = URL.createObjectURL(file)
    setPreview(objectUrl)
    setOcrProgress(0)
    try {
      const recognized = await recognizeReceiptImage(file, { onProgress: setOcrProgress })
      applyExtraction(recognized.text, recognized.lines)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'OCR could not process this image.')
    } finally {
      setOcrProgress(null)
    }
  }

  const handleFileInput = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.currentTarget.files?.[0]
    event.currentTarget.value = ''
    void processFile(file)
  }

  const handleDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    setDragging(false)
    void processFile(event.dataTransfer.files?.[0])
  }

  const confirmCandidate = (field: 'amount' | 'category', candidate: string) => {
    update(field, candidate)
    if (field === 'amount') {
      const confirmed = { ...extractedValuesRef.current, amount: candidate }
      extractedValuesRef.current = confirmed
      const policyText = formatPolicyBillText(recognizedText, confirmed)
      valuesRef.current = { ...valuesRef.current, bill_text: policyText }
      setValues(valuesRef.current)
      autoBillTextRef.current = policyText
    }
    setReview((current) => current.map((item) => item.field === field
      ? { ...item, status: 'confirmed', message: `${field === 'amount' ? 'Amount' : 'Category'} confirmed as ${field === 'amount' ? `₹${Number(candidate).toFixed(2)}` : candidate}. You can still edit the form value.` }
      : item))
  }

  const validateForReview = () => {
    const nextErrors = validateClaim(valuesRef.current)
    setErrors(nextErrors)
    if (Object.keys(nextErrors).length) {
      setError('Complete the required fields and correct the highlighted values before final review.')
      setFinalReview(false)
      return
    }
    setError('')
    setFinalReview(true)
  }

  const submitClaim = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const current = valuesRef.current
    const nextErrors = validateClaim(current)
    setErrors(nextErrors)
    if (Object.keys(nextErrors).length) {
      setError('Complete the required fields before submitting.')
      setFinalReview(false)
      return
    }
    if (!appConfig.apiBaseUrl) {
      setError('The claim API is not configured. Set VITE_API_BASE_URL and rebuild the frontend.')
      return
    }
    if (!membershipId) {
      setError('Your authenticated company membership is unavailable. Sign in again before submitting.')
      return
    }
    const payload: ClaimInput = {
      claim_id: current.claim_id.trim(), employee_id: current.employee_id.trim(), employee_grade: current.employee_grade.trim() || 'standard',
      trip_purpose: current.trip_purpose.trim(), travel_start: current.travel_start, travel_end: current.travel_end,
      vendor: current.vendor.trim(), bill_date: current.bill_date, invoice_number: current.invoice_number.trim(),
      amount: Number(current.amount), category: current.category,
      manager_approval_reference: current.manager_approval_reference.trim() || undefined,
      train_class: current.category === 'train' ? current.train_class || undefined : undefined,
      bill_text: current.bill_text,
    }
    setBusy(true)
    setError('')
    try {
      if (!onSubmit) throw new Error('Authenticated claim submission is unavailable.')
      // The backend uses claim_id as its idempotency key when no header is sent.
      // Store only this opaque identifier; never persist receipt content or auth data.
      if (!setPendingSubmissionId(membershipId, payload.claim_id)) {
        throw new Error('This browser cannot safely save a retry identifier. Enable local storage or use another supported browser before submitting.')
      }
      const result = await onSubmit(payload)
      clearPendingSubmissionId(membershipId)
      setRecoveredPending(false)
      onResult(result, payload)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'The claim could not be checked.')
    } finally {
      setBusy(false)
    }
  }

  const reset = () => {
    if (membershipId) clearPendingSubmissionId(membershipId)
    setRecoveredPending(false)
    clearReceipt()
    const next = { ...initialClaimForm, employee_id: employeeId || '', claim_id: generateClaimId(undefined, new Date(), membershipId) }
    valuesRef.current = next
    setValues(next)
    setErrors({})
    setReview([])
    setError('')
    setNotice('')
    setFinalReview(false)
  }

  return <>
    <PageHeader title="Submit a claim" subtitle="Upload your receipt first, review its details, then complete and submit your claim" />
    <div className="mx-auto max-w-5xl">
      <div className="mb-5 flex gap-3 rounded-xl border border-blue-200 bg-blue-50 p-4 text-sm text-blue-900"><AlertCircle size={18} className="mt-0.5 shrink-0"/><p>Receipt OCR runs in this browser; receipt images are not sent to the backend. Only the reviewed bill text and claim fields are sent to the claim API.</p></div>
      {recoveredPending && <div role="status" className="mb-5 rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950"><p className="font-semibold">A previous submission may have completed before this page was interrupted.</p><p className="mt-1">The claim ID has been retained for a safe retry. Re-enter the same claim details and receipt text to retry. The receipt is not stored in this browser. If this is a different claim, use Reset form to abandon the previous retry and create a new claim ID.</p></div>}
      <form onSubmit={submitClaim} noValidate className="space-y-6">
        {!finalReview ? <>
          <section aria-labelledby="upload-section" className="panel-card border-2 border-brand-200 p-5 shadow-sm sm:p-7">
            <SectionHeading number="1" id="upload-section" title="Upload Bill or Receipt" description="Start with a TXT, JPG, JPEG or PNG file. You can also drag a file into the area below."/>
            <div onDragEnter={(event) => { event.preventDefault(); setDragging(true) }} onDragOver={(event) => event.preventDefault()} onDragLeave={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node)) setDragging(false) }} onDrop={handleDrop} role="region" aria-label="Receipt drop zone" className={`mt-5 rounded-2xl border-2 border-dashed p-6 text-center transition sm:p-10 ${dragging ? 'border-brand-600 bg-blue-50' : 'border-slate-300 bg-slate-50'}`}>
              <Upload className="mx-auto text-brand-700" size={32}/>
              <p className="mt-3 font-semibold text-slate-800">Drag and drop a bill or receipt here</p>
              <p className="mt-1 text-sm text-slate-500">or browse your files · TXT, JPG, JPEG, PNG</p>
              <input ref={fileRef} type="file" accept=".txt,.jpg,.jpeg,.png,text/plain,image/jpeg,image/png" className="sr-only" onChange={handleFileInput} aria-label="Choose bill text or receipt"/>
              <button type="button" onClick={() => fileRef.current?.click()} disabled={ocrProgress !== null} className="secondary-button mt-4"><Upload size={16}/>{fileName ? 'Replace receipt' : 'Browse files'}</button>
            </div>
            {fileName && <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-3 text-sm"><span className="flex items-center gap-2 font-medium"><FileImage size={17}/>{fileName}</span><button type="button" className="inline-flex items-center gap-1 text-rose-700" onClick={clearReceipt}><X size={16}/>Remove</button></div>}
            {preview && <img src={preview} alt="Selected receipt preview" className="mt-4 max-h-72 max-w-full rounded-xl border border-slate-200 object-contain"/>}
            {ocrProgress !== null && <div className="mt-4" role="status"><p className="text-sm text-slate-600">Reading receipt… {ocrProgress}%</p><progress className="mt-2 w-full" max="100" value={ocrProgress}/></div>}
          </section>

          <section aria-labelledby="extracted-section" className="panel-card p-5 sm:p-7">
            <SectionHeading number="2" id="extracted-section" title="Review Extracted Information" description="Check the values recognized from your receipt. Correct them in the form below before submitting."/>
            {review.length === 0 ? <p className="mt-4 rounded-xl bg-slate-50 p-4 text-sm text-slate-600">Upload a receipt to see vendor, invoice number, bill date, payable amount and any category suggestion.</p> : <ul className="mt-4 grid gap-3 sm:grid-cols-2">
              {review.map((item) => <ReviewCard key={item.field} item={item} onConfirm={confirmCandidate}/>) }
            </ul>}
            {recognizedText && <details className="mt-4 rounded-xl border border-slate-200 p-4"><summary className="cursor-pointer text-sm font-semibold text-slate-700">View recognized receipt text</summary><pre className="mt-3 max-h-56 overflow-auto whitespace-pre-wrap rounded-lg bg-slate-50 p-3 font-mono text-xs text-slate-700">{recognizedText}</pre></details>}
            <details className="mt-3 rounded-xl border border-slate-200 p-4"><summary className="cursor-pointer text-sm font-semibold text-slate-700">Review or enter bill content sent to the checker</summary><label htmlFor="bill_text" className="field-label mt-3">Bill content</label><textarea id="bill_text" value={values.bill_text} onChange={(event) => update('bill_text', event.target.value)} rows={7} aria-invalid={Boolean(errors.bill_text)} className="field-control mt-2 min-h-36 resize-y font-mono text-sm" placeholder="Paste bill text or upload a receipt for extraction"/><FieldError error={errors.bill_text}/></details>
          </section>

          <section aria-labelledby="claim-section" className="panel-card p-5 sm:p-7">
            <SectionHeading number="3" id="claim-section" title="Claim Information" description="Add the employee and business context for this expense."/>
            <div className="mt-5 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
              <div><label htmlFor="claim_id" className="field-label">Claim ID</label><input id="claim_id" value={values.claim_id} readOnly className="field-control bg-slate-50 text-slate-600"/><p className="mt-1 text-xs text-slate-500">Generated automatically for this browser.</p></div>
              <div><label htmlFor="employee_id" className="field-label">Employee ID</label><input id="employee_id" value={values.employee_id} readOnly className="field-control bg-slate-50 text-slate-600"/><p className="mt-1 text-xs text-slate-500">From your authenticated company membership.</p></div>
              <Field label="Employee grade" name="employee_grade" value={values.employee_grade} update={update} required={false}/>
              <div className="sm:col-span-2 lg:col-span-3"><Field label="Business purpose" name="trip_purpose" value={values.trip_purpose} error={errors.trip_purpose} update={update} placeholder="e.g. Client meeting, business travel, team meeting"/></div>
            </div>
          </section>

          <section aria-labelledby="expense-section" className="panel-card p-5 sm:p-7">
            <SectionHeading number="4" id="expense-section" title="Travel and Expense" description="Confirm travel dates, receipt details, amount and category. All fields remain editable."/>
            <div className="mt-5 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
              <Field label="Travel start date" name="travel_start" type="date" value={values.travel_start} error={errors.travel_start} update={update}/>
              <Field label="Travel end date" name="travel_end" type="date" value={values.travel_end} error={errors.travel_end} update={update}/>
              <Field label="Bill date" name="bill_date" type="date" value={values.bill_date} error={errors.bill_date} update={update}/>
              <Field label="Vendor" name="vendor" value={values.vendor} error={errors.vendor} update={update}/>
              <Field label="Invoice number" name="invoice_number" value={values.invoice_number} error={errors.invoice_number} update={update}/>
              <Field label="Amount (₹)" name="amount" type="number" value={values.amount} error={errors.amount} update={update} min="0" step="0.01"/>
              <div><label htmlFor="category" className="field-label">Expense category<span className="ml-1 text-rose-600" aria-hidden="true">*</span></label><select id="category" value={values.category} aria-invalid={Boolean(errors.category)} aria-describedby={errors.category ? 'category-error' : undefined} onChange={(event) => update('category', event.target.value)} className="field-control"><option value="">Select a category</option>{['meal', 'hotel', 'cab', 'flight', 'train', 'other'].map((category) => <option key={category} value={category}>{category[0].toUpperCase() + category.slice(1)}</option>)}</select><FieldError error={errors.category} id="category-error"/></div>
              {values.category === 'train' && <div><label htmlFor="train_class" className="field-label">Train class<span className="ml-1 text-rose-600" aria-hidden="true">*</span></label><select id="train_class" value={values.train_class} onChange={(event) => update('train_class', event.target.value)} className="field-control"><option value="">Select ticket class</option>{['SL', 'CC', '3A', '2A', 'EC', '1A'].map((value) => <option key={value} value={value}>{value}</option>)}</select><p className="mt-1 text-xs text-slate-500">Required for the train-class eligibility check.</p></div>}
              <Field label="Manager approval reference (if applicable)" name="manager_approval_reference" value={values.manager_approval_reference} update={update} required={false} placeholder="Reference for weekend expense or train upgrade"/>
            </div>
            <p className="mt-4 text-xs text-slate-500">Bill date must fall within the travel period. Amount must be greater than zero.</p>
          </section>
          {notice && <p role="status" className="flex gap-2 rounded-lg bg-emerald-50 px-4 py-3 text-sm text-emerald-800"><CheckCircle2 size={17}/>{notice}</p>}
          {error && <div role="alert" className="rounded-lg bg-rose-50 px-4 py-3 text-sm text-rose-800">{error}</div>}
          <div className="flex flex-col-reverse justify-end gap-3 sm:flex-row"><button type="button" disabled={busy || ocrProgress !== null} onClick={reset} className="secondary-button">Reset form</button><button type="button" disabled={busy || ocrProgress !== null} onClick={validateForReview} className="primary-button">Review claim</button></div>
        </> : <section aria-labelledby="final-review-section" className="panel-card p-5 sm:p-7">
          <SectionHeading number="5" id="final-review-section" title="Final Claim Review and Submit" description="Confirm the details below before sending this claim to the configured service."/>
          <dl className="mt-5 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">{summaryRows(values).map(([label, value]) => <div key={label} className="rounded-xl border border-slate-100 bg-slate-50 p-4"><dt className="text-xs font-medium uppercase tracking-wide text-slate-500">{label}</dt><dd className="mt-1 break-words text-sm font-semibold text-slate-900">{value}</dd></div>)}</dl>
          {error && <div role="alert" className="mt-5 rounded-lg bg-rose-50 px-4 py-3 text-sm text-rose-800">{error}</div>}
          <div className="mt-7 flex flex-col-reverse justify-between gap-3 border-t border-slate-100 pt-6 sm:flex-row"><button type="button" disabled={busy} onClick={() => { setFinalReview(false); setError('') }} className="secondary-button">Edit claim</button><button type="submit" disabled={busy || ocrProgress !== null || Object.keys(validateClaim(values)).length > 0} className="primary-button">{busy ? <><LoaderCircle className="animate-spin" size={17}/>Submitting claim…</> : 'Submit claim'}</button></div>
        </section>}
      </form>
    </div>
  </>
}

function SectionHeading({ number, id, title, description }: { number: string; id: string; title: string; description: string }) {
  return <div className="flex items-start gap-3"><span aria-hidden="true" className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-brand-700 text-sm font-bold text-white">{number}</span><div><h2 id={id} className="section-title">{title}</h2><p className="section-description mt-1">{description}</p></div></div>
}

function ReviewCard({ item, onConfirm }: { item: ReviewItem; onConfirm: (field: 'amount' | 'category', candidate: string) => void }) {
  const status = item.status === 'accepted' ? 'Extracted' : item.status === 'matched' ? 'Matches entered value' : item.status === 'conflict' ? 'Check difference' : item.status === 'suggested' ? 'Suggested' : item.status === 'confirmed' ? 'Confirmed' : 'Manual review'
  const title = item.field === 'invoice_number' ? 'Invoice number' : item.field === 'bill_date' ? 'Bill date' : item.field === 'amount' ? 'Total payable amount' : item.field === 'category' ? 'Expense category' : 'Vendor'
  return <li className="rounded-xl border border-slate-200 bg-white p-4"><div className="flex flex-wrap items-center justify-between gap-2"><h3 className="text-sm font-semibold text-slate-800">{title}</h3><span className={`rounded-full px-2.5 py-1 text-xs font-semibold ${item.status === 'accepted' || item.status === 'matched' || item.status === 'confirmed' ? 'bg-emerald-50 text-emerald-800' : item.status === 'conflict' || item.status === 'uncertain' ? 'bg-amber-100 text-amber-900' : 'bg-slate-100 text-slate-700'}`}>{status}</span></div><p className="mt-2 text-sm text-slate-600">{item.message}</p>{item.confidence !== undefined && <p className="mt-1 text-xs text-slate-500">Confidence: {Math.round(item.confidence)}%</p>}{item.status === 'uncertain' && item.field === 'amount' && item.candidate && <button type="button" onClick={() => onConfirm('amount', item.candidate!)} className="secondary-button mt-3">Confirm ₹{Number(item.candidate).toFixed(2)}</button>}{item.status === 'suggested' && item.field === 'category' && item.candidate && <button type="button" onClick={() => onConfirm('category', item.candidate!)} className="secondary-button mt-3">Confirm Meal suggestion</button>}</li>
}

function Field({ label, name, value, update, error, type = 'text', min, step, required = true, placeholder }: { label: string; name: FormField; value: string; update: (name: FormField, value: string) => void; error?: string; type?: string; min?: string; step?: string; required?: boolean; placeholder?: string }) {
  return <div><label htmlFor={name} className="field-label">{label}{required && <span className="ml-1 text-rose-600" aria-hidden="true">*</span>}</label><input id={name} type={type} value={value} min={min} step={step} required={required} placeholder={placeholder} aria-invalid={Boolean(error)} aria-describedby={error ? `${name}-error` : undefined} onChange={(event) => update(name, event.target.value)} className={`field-control ${error ? 'border-rose-400' : ''}`}/><FieldError error={error} id={`${name}-error`}/></div>
}

function FieldError({ error, id }: { error?: string; id?: string }) { return error ? <p id={id} className="mt-1.5 text-xs text-rose-600">{error}</p> : null }

function summaryRows(values: ClaimFormValues) {
  return [
    ['Claim ID', values.claim_id], ['Employee ID', values.employee_id], ['Employee grade', titleCase(values.employee_grade) || 'Standard'],
    ['Business purpose', values.trip_purpose], ['Travel period', `${values.travel_start} to ${values.travel_end}`],
    ['Bill date', values.bill_date], ['Vendor', values.vendor], ['Invoice number', values.invoice_number],
    ['Amount', `₹${Number(values.amount).toFixed(2)}`], ['Category', titleCase(values.category)],
    ...(values.train_class ? [['Train class', values.train_class]] : []),
    ...(values.manager_approval_reference ? [['Manager approval reference', values.manager_approval_reference]] : []),
  ]
}

function titleCase(value: string) { return value ? value[0].toUpperCase() + value.slice(1) : 'Not selected' }

function compareField(field: FormField, value: string) {
  if (field === 'amount') return Number(value).toFixed(2)
  if (field === 'vendor' || field === 'invoice_number' || field === 'category') return value.trim().normalize('NFC').toLowerCase()
  return value.trim()
}

function conflictMessage(field: FormField, recognized: string, entered: string) {
  return `Receipt reads ${displayFieldValue(field, recognized)}, while the claim form says ${displayFieldValue(field, entered)}. Check and correct the difference.`
}

function displayFieldValue(field: FormField, value: string) {
  return field === 'amount' && Number.isFinite(Number(value)) ? `₹${Number(value).toFixed(2)}` : value
}
