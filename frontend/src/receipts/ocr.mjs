import { createWorker } from 'tesseract.js'

export const OCR_AUTO_FILL_CONFIDENCE = 88

export async function recognizeReceiptImage(image, { onProgress = () => {}, workerFactory = createWorker } = {}) {
  let worker
  try {
    worker = await workerFactory('eng', undefined, {
      logger: (event) => {
        if (typeof event?.progress === 'number') onProgress(Math.max(0, Math.min(100, Math.round(event.progress * 100))))
      },
    })
    const recognized = await worker.recognize(image, {}, { text: true, blocks: true })
    const text = typeof recognized?.data?.text === 'string' ? recognized.data.text.trim() : ''
    if (!text) throw new Error('NO_TEXT')
    return {
      text,
      confidence: Number.isFinite(recognized.data.confidence) ? recognized.data.confidence : null,
      lines: flattenLines(recognized.data.blocks, text, recognized.data.confidence),
    }
  } catch (error) {
    if (error instanceof Error && error.message === 'NO_TEXT') throw new Error('No text could be read from this image. Enter the bill text manually.')
    throw new Error('OCR could not process this image. Try a clearer JPG, JPEG, or PNG receipt, or enter the bill text manually.')
  } finally {
    if (worker) {
      try { await worker.terminate() } catch { /* OCR worker cleanup is best effort. */ }
    }
  }
}

function flattenLines(blocks, fallbackText, fallbackConfidence) {
  const lines = []
  for (const block of blocks || []) {
    for (const paragraph of block.paragraphs || []) {
      for (const line of paragraph.lines || []) {
        if (typeof line.text === 'string' && line.text.trim()) {
          lines.push({ text: line.text.trim(), confidence: Number.isFinite(line.confidence) ? line.confidence : fallbackConfidence })
        }
      }
    }
  }
  if (lines.length === 0) return fallbackText.split(/\r?\n/).filter(Boolean).map((text) => ({ text, confidence: fallbackConfidence }))
  return lines
}

export function extractReceiptFields(lines, threshold = OCR_AUTO_FILL_CONFIDENCE) {
  const result = { values: {}, review: [] }
  const candidates = findCandidates(lines || [])
  const fields = [
    ['VENDOR', 'vendor'], ['INVOICE', 'invoice_number'], ['DATE', 'bill_date'],
    ['AMOUNT', 'amount'], ['CATEGORY', 'category'],
  ]
  for (const [label, field] of fields) {
    const candidate = candidates.get(label)
    if (!candidate) {
      result.review.push({ field, status: 'missing', message: `Review ${field.replaceAll('_', ' ')} manually; OCR did not find it.` })
      continue
    }
    const converted = convertField(label, candidate.value)
    if (Number(candidate.confidence) < threshold || converted === null) {
      const confidence = Number(candidate.confidence) || 0
      result.review.push({ field, status: 'uncertain', candidate: candidate.value, confidence, message: `Review ${field.replaceAll('_', ' ')} manually; OCR confidence or format was insufficient (${Math.round(confidence)}% confidence). OCR read: “${candidate.value}”.` })
      continue
    }
    result.values[field] = converted
    result.review.push({ field, status: 'accepted', candidate: converted, confidence: Number(candidate.confidence), message: `OCR read “${converted}” with ${Math.round(candidate.confidence)}% confidence.` })
  }
  const categoryReview = result.review.find((item) => item.field === 'category')
  if (categoryReview?.status === 'missing') {
    const foodEvidence = findFoodEvidence(lines || [])
    if (foodEvidence) {
      categoryReview.status = 'suggested'
      categoryReview.candidate = 'meal'
      categoryReview.confidence = foodEvidence.confidence
      categoryReview.message = `Food or restaurant items were recognized${foodEvidence.example ? ` (“${foodEvidence.example}”)` : ''}. Confirm Meal if this is the correct claim category.`
    }
  }
  return result
}

function findCandidates(lines) {
  const candidates = new Map()
  const set = (label, value, confidence, priority = 1) => {
    if (!value) return
    const current = candidates.get(label)
    if (!current || priority > current.priority) candidates.set(label, { value: value.trim(), confidence, priority })
  }

  for (const line of lines) {
    const text = String(line.text || '').trim()
    const confidence = Number.isFinite(line.confidence) ? line.confidence : 0
    let match = /^\s*(?:VENDOR|MERCHANT|SOLD\s+BY)\s*[:\-]\s*(.+?)\s*$/i.exec(text)
    if (match) set('VENDOR', match[1], confidence, 3)

    match = /^\s*(?:INVOICE(?:\s*(?:NO\.?|NUMBER|#))?|BILL\s*(?:NO\.?|NUMBER|#))\s*[:#\-]?\s*(.+?)\s*$/i.exec(text)
    if (match && !/^no\.?$/i.test(match[1])) set('INVOICE', match[1], confidence, 3)

    match = /^\s*(?:(?:BILL|INVOICE)\s+)?DATE\s*[:\-]?\s*(.+?)\s*$/i.exec(text)
    if (match) set('DATE', match[1], confidence, 3)

    const totalMatch = matchTotalAmount(text)
    match = totalMatch
    if (match) {
      const rank = /^(?:GRAND\s+TOTAL|FINAL\s+(?:TOTAL|AMOUNT)|TOTAL\s+PAYABLE|AMOUNT\s+PAID)/i.test(totalMatch.label) ? 6 : /^(?:TOTAL\s+(?:DUE|AMOUNT)|AMOUNT\s+(?:DUE|PAYABLE)|NET\s+(?:AMOUNT|PAYABLE))/i.test(totalMatch.label) ? 5 : 3
      set('AMOUNT', match.amount, confidence, rank)
    } else {
      match = /^\s*AMOUNT\s*[:=\-]\s*(?:₹|INR\b|Rs\.?\s*)?\s*(.+?)\s*$/i.exec(text)
      if (match) set('AMOUNT', match[1], confidence, 1)
    }

    match = /^\s*CATEGORY\s*[:=\-]\s*(.+?)\s*$/i.exec(text)
    if (match) set('CATEGORY', match[1], confidence, 3)
  }

  if (!candidates.has('VENDOR')) {
    const possible = lines.slice(0, 8).map((line, index) => {
      const confidence = Number.isFinite(line.confidence) ? line.confidence : 0
      const text = cleanHeaderText(String(line.text || ''))
      return { text, confidence, index, score: vendorHeaderScore(text, confidence, index) }
    }).filter((candidate) => candidate.score > 0).sort((a, b) => b.score - a.score || a.index - b.index)
    if (possible[0]) set('VENDOR', possible[0].text, possible[0].confidence, 1)
  }
  return candidates
}

function cleanHeaderText(value) {
  return value.replace(/[\p{S}\p{P}]/gu, (character) => /[&'’.-]/u.test(character) ? character : ' ')
    .replace(/\s+/g, ' ').trim().replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu, '')
}

function vendorHeaderScore(text, confidence, index) {
  if (!text || text.length > 64 || !/[\p{L}]/u.test(text)) return 0
  if (/^(?:tax\s+)?invoice|^(?:receipt|bill|date|time|invoice\s+no|invoice\s+number|tel\b|phone\b|address\b|item\b|subtotal\b|tax\b|total\b|thank\s+you\b)/i.test(text)) return 0
  if (/\b(?:tel|telephone|phone|fax|email|www\.|https?:|street|st\.?|road|rd\.?|avenue|ave\.?|boulevard|blvd\.?|zip|postcode|business\s+park)\b/i.test(text)) return 0
  if (/\d{4,}/.test(text) || (text.match(/\d/g) || []).length > 2) return 0
  if (/[.!?]{1,}|\b(?:good\s+food|good\s+mood|thank\s+you|have\s+a\s+nice|quality\s+service)\b/i.test(text)) return 0
  const words = text.split(/\s+/)
  if (words.length > 6) return 0
  const merchantCue = /\b(?:cafe|café|restaurant|ristorante|hotel|inn|bakery|bistro|diner|market|store|foods?|kitchen|grill|coffee|shop|limited|ltd|inc|llc|co\.?|corp\.?|catering)\b/i.test(text)
  const mostlyCaps = text === text.toLocaleUpperCase() && /[A-Z]/.test(text)
  const letterRatio = (text.match(/[\p{L}]/gu) || []).length / text.length
  if (!merchantCue && (letterRatio < 0.55 || words.length > 4 || mostlyCaps)) return 0
  return 10 + (merchantCue ? 16 : 0) + Math.min(confidence, 100) / 20 - index * 1.25 + (words.length <= 4 ? 2 : 0)
}

function matchTotalAmount(text) {
  const normalized = text.replace(/[\u00a0\u202f]/g, ' ').replace(/\s+/g, ' ').trim()
  const pattern = /^\s*(GRAND\s+TOTAL|FINAL\s+TOTAL|FINAL\s+AMOUNT|NET\s+AMOUNT|NET\s+PAYABLE|TOTAL\s+(?:PAYABLE|DUE|AMOUNT)|AMOUNT\s+(?:PAID|DUE|PAYABLE)|TOTAL)\b\s*(?:[:=\-]\s*)?(?:(?:₹|INR\b|R\s*S\.?\s*|[$€£¥])\s*)?([0-9](?:[0-9, ]*[0-9])?(?:\s*\.\s*[0-9]{1,2})?)/i
  const match = pattern.exec(normalized)
  if (!match) return null
  const amount = match[2].replace(/[\s,]/g, '').replace(/\s*\.\s*/, '.')
  return { label: match[1].toUpperCase().replace(/\s+/g, ' '), amount }
}

function findFoodEvidence(lines) {
  const foodPattern = /\b(?:salad|sandwich|chicken|soup|burger|pizza|pasta|rice|noodles?|meal|lunch|dinner|breakfast|coffee|espresso|tea|latte|cappuccino|juice|water|cake|pastr(?:y|ies)|cookie|cookies|bread|dessert|fries|wrap|taco|curry|biryani|snack|beverage)\b/i
  for (const line of lines) {
    const text = String(line.text || '').trim()
    if (/^(?:vendor|merchant|sold\s+by|subtotal|tax|vat|gst|total|grand total|amount due|invoice|date|time|item\s+amount)\b/i.test(text)) continue
    const match = foodPattern.exec(text)
    if (match) return { example: text.slice(0, 48), confidence: Number.isFinite(line.confidence) ? line.confidence : 0 }
  }
  return null
}

function convertField(label, value) {
  if (label === 'DATE') {
    return parseReceiptDate(value)
  }
  if (label === 'AMOUNT') {
    const normalized = value.replace(/[₹$€£¥,\s]/g, '')
    if (!/^\d+(?:\.\d{1,2})?$/.test(normalized)) return null
    const amount = Number(normalized)
    return Number.isFinite(amount) && amount > 0 ? amount.toFixed(2) : null
  }
  if (label === 'CATEGORY') {
    const normalized = value.trim().toLowerCase()
    return ['meal', 'hotel', 'cab', 'flight', 'train', 'other'].includes(normalized) ? normalized : null
  }
  return value || null
}

function parseReceiptDate(value) {
  const text = String(value || '').trim()
  let match = /\b(\d{4})-(\d{1,2})-(\d{1,2})\b/.exec(text)
  if (match) return validDate(Number(match[1]), Number(match[2]), Number(match[3]))

  match = /\b(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})\b/.exec(text)
  if (match) {
    let first = Number(match[1]), second = Number(match[2]), year = Number(match[3])
    if (year < 100) year += year >= 70 ? 1900 : 2000
    if (first > 12 && second <= 12) return validDate(year, second, first)
    if (second > 12 && first <= 12) return validDate(year, first, second)
    if (first <= 12 && second <= 12) return null
    return null
  }

  const months = 'jan feb mar apr may jun jul aug sep oct nov dec'.split(' ')
  const monthPattern = '(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)'
  match = new RegExp(`\\b${monthPattern}\\s+(\\d{1,2}),?\\s+(\\d{4})\\b`, 'i').exec(text)
  if (match) return validDate(Number(match[3]), monthIndex(match[1], months), Number(match[2]))
  match = new RegExp(`\\b(\\d{1,2})\\s+${monthPattern}\\s+(\\d{4})\\b`, 'i').exec(text)
  if (match) return validDate(Number(match[3]), monthIndex(match[2], months), Number(match[1]))
  return null
}

function monthIndex(name, months) { return months.indexOf(name.slice(0, 3).toLowerCase()) + 1 }

function validDate(year, month, day) {
  if (!year || !month || !day) return null
  const iso = `${String(year).padStart(4, '0')}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`
  const parsed = new Date(`${iso}T00:00:00.000Z`)
  return Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0, 10) === iso ? iso : null
}

export function formatPolicyBillText(rawText, values) {
  const labels = [
    ['vendor', 'VENDOR'], ['bill_date', 'DATE'], ['invoice_number', 'INVOICE'],
    ['amount', 'AMOUNT'], ['category', 'CATEGORY'],
  ]
  const structured = labels.filter(([field]) => values[field]).map(([field, label]) => `${label}: ${values[field]}`)
  return structured.length ? `${structured.join('\n')}\n\nOCR text for review:\n${String(rawText || '').trim()}` : String(rawText || '').trim()
}
