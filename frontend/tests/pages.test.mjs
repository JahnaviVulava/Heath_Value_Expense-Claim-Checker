import test, { before, after } from 'node:test'
import assert from 'node:assert/strict'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

const frontendRoot = fileURLToPath(new URL('..', import.meta.url))
let vite
let DashboardPage
let SubmitClaimPage
let HistoryPage
let AboutPage
let navigationItems
let App
let Sidebar

before(async () => {
  vite = await createServer({
    root: frontendRoot,
    configFile: path.join(frontendRoot, 'vite.config.ts'),
    appType: 'custom',
    logLevel: 'error',
    server: { middlewareMode: true },
  })
  ;({ DashboardPage } = await vite.ssrLoadModule('/src/pages/DashboardPage.tsx'))
  ;({ SubmitClaimPage } = await vite.ssrLoadModule('/src/pages/SubmitClaimPage.tsx'))
  ;({ HistoryPage } = await vite.ssrLoadModule('/src/pages/HistoryPage.tsx'))
  ;({ AboutPage } = await vite.ssrLoadModule('/src/pages/AboutPage.tsx'))
  ;({ navigationItems } = await vite.ssrLoadModule('/src/navigation.ts'))
  ;({ default: App } = await vite.ssrLoadModule('/src/App.tsx'))
  ;({ Sidebar } = await vite.ssrLoadModule('/src/components/Sidebar.tsx'))
})

after(async () => {
  await vite?.close()
})

function html(Component, props = {}) {
  return renderToStaticMarkup(React.createElement(Component, props))
}

test('navigation model includes the four working page destinations', () => {
  assert.deepEqual(navigationItems, [
    { id: 'dashboard', label: 'Dashboard' },
    { id: 'submit', label: 'Submit Claim' },
    { id: 'history', label: 'Claim History' },
    { id: 'about', label: 'About' },
  ])
})

test('sidebar renders all destinations and marks the active page', () => {
  const page = html(Sidebar, { page: 'dashboard', health: 'offline', onNavigate() {} })
  for (const label of ['Dashboard', 'Submit Claim', 'Claim History', 'About']) {
    assert.ok(page.includes(label), `${label} should be present in the sidebar`)
  }
  assert.match(page, /aria-current="page"/)
})

test('application shell includes responsive sidebar and content breakpoints', () => {
  const page = html(App)
  assert.match(page, /md:flex/)
  assert.match(page, /md:sticky/)
  assert.match(page, /md:hidden/)
  assert.match(page, /sm:grid-cols-2/)
  assert.match(page, /xl:grid-cols-4/)
})

test('dashboard shows actual local counts and no fabricated claims', () => {
  const page = html(DashboardPage, { entries: [], health: 'offline', healthLoading: false, onRefresh() {}, onNavigate() {}, onOpen() {} })
  assert.match(page, /Total claims checked/)
  assert.match(page, /No local claim checks yet/)
  assert.match(page, /connection only; does not verify database health/)
  assert.doesNotMatch(page, /Sarah Wilson|EC-1047|248/)
})

test('submit page renders supported schema fields and text-only bill entry', () => {
  const page = html(SubmitClaimPage, { onResult() {} })
  for (const field of ['claim_id', 'employee_id', 'employee_grade', 'trip_purpose', 'travel_start', 'travel_end', 'vendor', 'bill_date', 'invoice_number', 'amount', 'category', 'bill_text']) {
    assert.match(page, new RegExp(`id="${field}"`), `${field} should be present`)
  }
  assert.match(page, /\.txt,.jpg,.jpeg,.png,text\/plain,image\/jpeg,image\/png/)
  assert.match(page, /Tesseract|OCR/i)
  assert.doesNotMatch(page, /PDF/)
})

test('history page is explicit that records are not persisted', () => {
  const page = html(HistoryPage, { entries: [], storageAvailable: true, onClear: () => true, onOpen() {} })
  assert.match(page, /No saved claim checks/)
  assert.match(page, /stored locally in the current browser/)
  assert.doesNotMatch(page, /EC-1047|Sarah Wilson/)
})

test('about page explains benchmark rules and project stack', () => {
  const page = html(AboutPage)
  assert.match(page, /synthetic benchmark/)
  assert.match(page, /B0–B8/)
  assert.match(page, /not by machine learning or AI/)
  for (const technology of ['React', 'Vite', 'TypeScript', 'Tailwind CSS', 'FastAPI']) {
    assert.ok(page.includes(technology), `${technology} should be listed`)
  }
})
