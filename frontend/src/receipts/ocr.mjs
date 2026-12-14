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
  const rules = [
    ['VENDOR', 'vendor'],
    ['INVOICE', 'invoice_number'],
    ['DATE', 'bill_date'],
    ['AMOUNT', 'amount'],
  ]
  const candidates = new Map()
  for (const line of lines || []) {
    const match = /^\s*(VENDOR|INVOICE|DATE|AMOUNT)\s*:\s*(.*?)\s*$/i.exec(line.text || '')
    if (match) candidates.set(match[1].toUpperCase(), { value: match[2].trim(), confidence: line.confidence })
  }
  for (const [label, field] of rules) {
    const candidate = candidates.get(label)
    if (!candidate?.value) {
      result.review.push({ field, status: 'missing', message: `Review ${field.replaceAll('_', ' ')} manually; OCR did not find it.` })
      continue
    }
    const converted = convertField(label, candidate.value)
    if (Number(candidate.confidence) < threshold || converted === null) {
      result.review.push({ field, status: 'uncertain', candidate: candidate.value, confidence: Number(candidate.confidence) || 0, message: `Review ${field.replaceAll('_', ' ')} manually; OCR confidence or format was insufficient.` })
      continue
    }
    result.values[field] = converted
    result.review.push({ field, status: 'accepted', candidate: converted, confidence: Number(candidate.confidence) })
  }
  return result
}

function convertField(label, value) {
  if (label === 'DATE') {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return null
    const date = new Date(`${value}T00:00:00.000Z`)
    return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value ? value : null
  }
  if (label === 'AMOUNT') {
    const normalized = value.replace(/[₹$€£,\s]/g, '')
    if (!/^\d+(?:\.\d{1,2})?$/.test(normalized)) return null
    const amount = Number(normalized)
    return Number.isFinite(amount) && amount > 0 ? String(amount) : null
  }
  return value || null
}
