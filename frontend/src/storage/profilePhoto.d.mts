export function saveProfilePhoto(blob: Blob, factory?: IDBFactory): Promise<IDBValidKey>
export function loadProfilePhoto(factory?: IDBFactory): Promise<Blob | undefined>
export function removeProfilePhoto(factory?: IDBFactory): Promise<void>
