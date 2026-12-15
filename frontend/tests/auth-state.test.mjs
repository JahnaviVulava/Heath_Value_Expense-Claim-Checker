import test from 'node:test'
import assert from 'node:assert/strict'
import { createSessionGeneration } from '../src/auth/sessionGeneration.mjs'
import { canAccessPage, hasRecognizedRole } from '../src/auth/roles.mjs'

test('a late 401 from an older authenticated request cannot own the newer session', () => {
  const session = createSessionGeneration()
  const requestGeneration = session.current()
  session.advance() // logout
  session.advance() // login as another account
  assert.equal(session.owns(requestGeneration), false)
  assert.equal(session.owns(session.current()), true)
})

test('only recognized roles receive application page access', () => {
  for (const roles of [[], ['UNKNOWN'], ['UNKNOWN', 'FUTURE_ROLE']]) {
    assert.equal(hasRecognizedRole(roles), false)
    for (const page of ['dashboard', 'submit', 'history', 'about', 'result']) assert.equal(canAccessPage(roles, page), false)
  }
  assert.equal(canAccessPage(['EMPLOYEE'], 'submit'), true)
  assert.equal(canAccessPage(['FINANCE'], 'submit'), false)
  assert.equal(canAccessPage(['ADMIN'], 'about'), true)
})
