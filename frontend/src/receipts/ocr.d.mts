export const OCR_AUTO_FILL_CONFIDENCE: number
export type ReceiptLine = { text: string; confidence?: number }
export function recognizeReceiptImage(image: Blob | string, options?: { onProgress?: (percent: number) => void; workerFactory?: (...args: any[]) => Promise<any> }): Promise<{ text: string; confidence: number | null; lines: ReceiptLine[] }>
export function extractReceiptFields(lines: ReceiptLine[], threshold?: number): { values: Record<string,string>; review: { field:string; status:string; message:string; confidence?:number; candidate?:string }[] }
export function formatPolicyBillText(rawText: string, values: Record<string,string>): string
