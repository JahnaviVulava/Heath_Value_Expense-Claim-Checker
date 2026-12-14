export function validateReceiptFile(file: Pick<File, 'name' | 'size' | 'type'> | null): { valid: boolean; kind?: 'text' | 'image'; error?: string }
export function validateProfileImage(file: Pick<File, 'name' | 'size' | 'type'> | null): { valid: boolean; error?: string }
