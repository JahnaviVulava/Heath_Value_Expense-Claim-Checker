import { spawn, spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync } from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const projectRoot = fileURLToPath(new URL('../..', import.meta.url))
const tempDir = mkdtempSync(path.join(os.tmpdir(), 'expense-checker-e2e-'))
const dbPath = path.join(tempDir, 'test.sqlite3')
const schema = `import sqlite3,sys
c=sqlite3.connect(sys.argv[1])
c.executescript("""
CREATE TABLE claims (claim_id TEXT PRIMARY KEY, employee_id TEXT NOT NULL, employee_grade TEXT, trip_purpose TEXT, travel_start TEXT, travel_end TEXT, vendor TEXT, bill_date TEXT, invoice_number TEXT, amount NUMERIC, category TEXT, bill_text_path TEXT, decision TEXT, reason TEXT);
CREATE TABLE expense_history (history_id INTEGER PRIMARY KEY, employee_id TEXT NOT NULL, expense_date TEXT NOT NULL, vendor TEXT, invoice_number TEXT, amount NUMERIC, category TEXT);
""")
c.commit();c.close()`
const create = spawnSync('python', ['-c', schema, dbPath], { cwd: projectRoot, stdio: 'inherit' })
if (create.status !== 0) { rmSync(tempDir, { recursive: true, force: true }); process.exit(create.status || 1) }

const env = { ...process.env, DATABASE_BACKEND: 'sqlite', DATABASE_PATH: dbPath, CORS_ORIGINS: 'http://127.0.0.1:5173' }
const child = spawn('python', ['-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8000'], { cwd: projectRoot, env, stdio: 'inherit', windowsHide: true })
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
