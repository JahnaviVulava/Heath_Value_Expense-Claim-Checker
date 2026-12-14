const DB_NAME = 'expense-claim-checker-local'
const STORE = 'profile'
const KEY = 'avatar'

function openDb(factory = globalThis.indexedDB) {
  if (!factory) return Promise.reject(new Error('Local profile storage is unavailable in this browser.'))
  return new Promise((resolve, reject) => {
    const request = factory.open(DB_NAME, 1)
    request.onupgradeneeded = () => request.result.createObjectStore(STORE)
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(new Error('Local profile storage could not be opened.'))
  })
}

async function operation(mode, run, factory) {
  const db = await openDb(factory)
  try {
    return await new Promise((resolve, reject) => {
      const tx = db.transaction(STORE, mode)
      const request = run(tx.objectStore(STORE))
      let result
      request.onsuccess = () => { result = request.result }
      request.onerror = () => reject(new Error('Local profile storage operation failed.'))
      tx.oncomplete = () => resolve(result)
      tx.onabort = () => reject(new Error('Local profile storage operation failed.'))
      tx.onerror = () => reject(new Error('Local profile storage operation failed.'))
    })
  } finally { db.close() }
}

export function saveProfilePhoto(blob, factory) { return operation('readwrite', store => store.put(blob, KEY), factory) }
export function loadProfilePhoto(factory) { return operation('readonly', store => store.get(KEY), factory) }
export async function removeProfilePhoto(factory) { await operation('readwrite', store => store.delete(KEY), factory) }
