import test from 'node:test'
import assert from 'node:assert/strict'
import { isSupportedTextBill, readTextBillFile, validateClaim } from '../src/validation.mjs'

const validForm = {
  claim_id: '',
  employee_id: '',
  employee_grade: 'standard',
  trip_purpose: '',
  travel_start: '',
  travel_end: '',
  vendor: '',
  bill_date: '',
  invoice_number: '',
  amount: '',
  category: '',
  bill_text: '',
  claim_id: 'CLM-101',
  employee_id: 'EMP-002',
  trip_purpose: 'Client meeting',
  travel_start: '2026-04-10',
  travel_end: '2026-04-12',
  vendor: 'City Cafe',
  bill_date: '2026-04-11',
  invoice_number: 'INV-987',
  amount: '450.50',
  category: 'meal',
  bill_text: 'VENDOR: City Cafe\nDATE: 2026-04-11\nINVOICE: INV-987\nAMOUNT: 450.50\nCATEGORY: meal',
}

test('accepts a complete valid form and optional employee grade', () => {
  assert.deepEqual(validateClaim(validForm), {})
  assert.deepEqual(validateClaim({ ...validForm, employee_grade: '' }), {})
})

test('requires every policy-required form field', () => {
  const required = [
    'claim_id', 'employee_id', 'trip_purpose', 'travel_start', 'travel_end',
    'vendor', 'bill_date', 'invoice_number', 'amount', 'category', 'bill_text',
  ]
  for (const field of required) {
    const errors = validateClaim({ ...validForm, [field]: '   ' })
    assert.equal(errors[field], 'This field is required.', `${field} should be required`)
  }
})

test('rejects nonpositive and nonnumeric amounts', () => {
  for (const amount of ['0', '-1', 'nope', 'Infinity']) {
    assert.equal(validateClaim({ ...validForm, amount }).amount, 'Enter an amount greater than zero.')
  }
})

test('rejects malformed calendar dates and travel ranges in reverse order', () => {
  assert.equal(validateClaim({ ...validForm, bill_date: '2026-02-30' }).bill_date, 'Enter a valid date.')
  assert.equal(validateClaim({ ...validForm, travel_start: '10/04/2026' }).travel_start, 'Enter a valid date.')
  assert.equal(validateClaim({ ...validForm, travel_start: '2026-04-12', travel_end: '2026-04-10' }).travel_end, 'Travel end date must be on or after the start date.')
  assert.equal(validateClaim({ ...validForm, bill_date: '2026-04-13' }).bill_date, 'Bill date must fall within the travel period.')
  assert.deepEqual(validateClaim({ ...validForm, bill_date: '2026-04-10' }), {})
})

test('rejects unsupported category values', () => {
  assert.equal(validateClaim({ ...validForm, category: 'snacks' }).category, 'Choose a supported expense category.')
})

test('accepts only .txt bills with a compatible or unspecified text MIME type', () => {
  assert.equal(isSupportedTextBill({ name: 'receipt.TXT', type: 'text/plain' }), true)
  assert.equal(isSupportedTextBill({ name: 'receipt.txt', type: '' }), true)
  assert.equal(isSupportedTextBill({ name: 'receipt.txt', type: 'application/pdf' }), false)
  assert.equal(isSupportedTextBill({ name: 'receipt.pdf', type: 'text/plain' }), false)
})

test('loads selected text file contents without changing them', async () => {
  const originalReader = globalThis.FileReader
  class MockFileReader {
    result = null
    onload = null
    onerror = null
    onabort = null
    readAsText(file) {
      this.result = file.contentForTest
      this.onload?.()
    }
  }
  globalThis.FileReader = MockFileReader
  try {
    const file = new File(['ignored'], 'bill.txt', { type: 'text/plain' })
    file.contentForTest = 'VENDOR: City Cafe\nAMOUNT: 450.50'
    assert.equal(await readTextBillFile(file), file.contentForTest)
  } finally {
    if (originalReader === undefined) delete globalThis.FileReader
    else globalThis.FileReader = originalReader
  }
})

test('reports failed text file reads', async () => {
  const originalReader = globalThis.FileReader
  class FailingFileReader {
    result = null
    onload = null
    onerror = null
    onabort = null
    readAsText() { this.onerror?.() }
  }
  globalThis.FileReader = FailingFileReader
  try {
    await assert.rejects(readTextBillFile(new File(['x'], 'bill.txt')), /could not be read/)
  } finally {
    if (originalReader === undefined) delete globalThis.FileReader
    else globalThis.FileReader = originalReader
  }
})
