import { spawn, spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync } from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const projectRoot = fileURLToPath(new URL('../..', import.meta.url))
const tempDir = mkdtempSync(path.join(os.tmpdir(), 'expense-checker-e2e-'))
const dbPath = path.join(tempDir, 'empty-test.sqlite3')
const apiPort = process.env.E2E_API_PORT || '18080'
// This browser harness uses only a newly created empty database. It never reads benchmark data.
const create = spawnSync('python', ['-c', 'import sqlite3,sys; sqlite3.connect(sys.argv[1]).close()', dbPath], { cwd: projectRoot, stdio: 'inherit' })
if (create.status !== 0) { rmSync(tempDir, { recursive: true, force: true }); process.exit(create.status || 1) }

const env = {
  ...process.env,
  DATABASE_BACKEND: 'sqlite', DATABASE_URL: '', DATABASE_PATH: dbPath,
  APP_DATABASE_BACKEND: 'sqlite', APP_DATABASE_URL: '', APP_DATABASE_PATH: path.join(tempDir, 'empty-operational.sqlite3'),
  AUTH_ENABLED: 'false', CORS_ORIGINS: 'http://127.0.0.1:5174',
}
const child = spawn('python', ['-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', apiPort], { cwd: projectRoot, env, stdio: 'inherit', windowsHide: true })
let stopping = false
async function stop() {
  if (stopping) return
  stopping = true
  if (child.exitCode === null) child.kill('SIGTERM')
  await new Promise(resolve => { if (child.exitCode !== null) resolve(); else child.once('exit', resolve) })
  rmSync(tempDir, { recursive: true, force: true })
}
process.on('SIGINT', () => { void stop().then(() => process.exit(130)) })
process.on('SIGTERM', () => { void stop().then(() => process.exit(143)) })
child.on('exit', code => { if (!stopping) { void stop().then(() => process.exit(code || 0)) } })
