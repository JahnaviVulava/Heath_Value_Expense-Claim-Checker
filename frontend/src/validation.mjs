const requiredFields = [
  'claim_id', 'employee_id', 'trip_purpose', 'travel_start', 'travel_end',
  'vendor', 'bill_date', 'invoice_number', 'amount', 'category', 'bill_text',
]

export function validateClaim(values) {
  const errors = {}
  for (const field of requiredFields) {
    if (!values[field].trim()) errors[field] = 'This field is required.'
  }
  if (values.amount.trim()) {
    const amount = Number(values.amount)
    if (!Number.isFinite(amount) || amount <= 0) errors.amount = 'Enter an amount greater than zero.'
  }
  for (const field of ['travel_start', 'travel_end', 'bill_date']) {
    if (values[field].trim() && !isISODate(values[field])) errors[field] = 'Enter a valid date.'
  }
  if (values.travel_start.trim() && values.travel_end.trim() &&
      isISODate(values.travel_start) && isISODate(values.travel_end) &&
      values.travel_start > values.travel_end) {
    errors.travel_end = 'Travel end date must be on or after the start date.'
  }
  if (isISODate(values.travel_start) && isISODate(values.travel_end) && isISODate(values.bill_date) &&
      values.travel_start <= values.travel_end &&
      (values.bill_date < values.travel_start || values.bill_date > values.travel_end)) {
    errors.bill_date = 'Bill date must fall within the travel period.'
  }
  if (values.category.trim() && !['meal', 'hotel', 'cab', 'flight', 'train', 'other'].includes(values.category)) {
    errors.category = 'Choose a supported expense category.'
  }
  return errors
}

function isISODate(value) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false
  const date = new Date(`${value}T00:00:00.000Z`)
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value
}

export function isSupportedTextBill(file) {
  const hasTextExtension = file.name.toLowerCase().endsWith('.txt')
  const hasCompatibleMime = file.type === '' || file.type === 'text/plain'
  return hasTextExtension && hasCompatibleMime
}

export function readTextBillFile(file) {
  return new Promise((resolve, reject) => {
    if (typeof FileReader === 'undefined') {
      reject(new Error('Text file reading is not available in this browser.'))
      return
    }
    const reader = new FileReader()
    reader.onload = () => typeof reader.result === 'string'
      ? resolve(reader.result)
      : reject(new Error('The selected text file could not be read.'))
    reader.onerror = () => reject(new Error('The selected text file could not be read.'))
    reader.onabort = () => reject(new Error('Text file reading was cancelled.'))
    reader.readAsText(file)
  })
}
