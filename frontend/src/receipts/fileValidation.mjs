const IMAGE_LIMIT = 10 * 1024 * 1024
const TEXT_LIMIT = 5 * 1024 * 1024
const PROFILE_IMAGE_LIMIT = 2 * 1024 * 1024

export function validateReceiptFile(file) {
  if (!file || typeof file.name !== 'string') return { valid: false, error: 'Choose a receipt file.' }
  if (file.size === 0) return { valid: false, error: 'The selected file is empty.' }
  const name = file.name.toLowerCase()
  if (name.endsWith('.txt')) {
    if (file.type && file.type !== 'text/plain') return { valid: false, error: 'TXT receipts must have the text/plain file type.' }
    if (file.size > TEXT_LIMIT) return { valid: false, error: 'TXT receipts must be 5 MB or smaller.' }
    return { valid: true, kind: 'text' }
  }
  const imageType = name.endsWith('.jpg') || name.endsWith('.jpeg') ? 'image/jpeg'
    : name.endsWith('.png') ? 'image/png' : null
  if (!imageType) return { valid: false, error: 'Choose a TXT, JPG, JPEG, or PNG receipt.' }
  if (file.type !== imageType) return { valid: false, error: 'The file extension and image MIME type do not match.' }
  if (file.size > IMAGE_LIMIT) return { valid: false, error: 'Receipt images must be 10 MB or smaller.' }
  return { valid: true, kind: 'image' }
}

export function validateProfileImage(file) {
  if (!file || typeof file.name !== 'string' || file.size === 0) return { valid: false, error: 'Choose a non-empty JPG, JPEG, or PNG image.' }
  const name = file.name.toLowerCase()
  const expected = name.endsWith('.jpg') || name.endsWith('.jpeg') ? 'image/jpeg'
    : name.endsWith('.png') ? 'image/png' : null
  if (!expected || file.type !== expected) return { valid: false, error: 'Profile photo must be a JPG, JPEG, or PNG image with a matching file type.' }
  if (file.size > PROFILE_IMAGE_LIMIT) return { valid: false, error: 'Profile photos must be 2 MB or smaller.' }
  return { valid: true }
}
