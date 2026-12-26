// Exercise the real card and its handlers without a browser or extra test dependencies.
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'
import { setImmediate } from 'node:timers/promises'
import vm from 'node:vm'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import ts from 'typescript'

const source = await readFile(new URL('../src/pages/SettingsPage.tsx', import.meta.url), 'utf8')
const file = ts.createSourceFile('SettingsPage.tsx', source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
const card = file.statements.find((node) => ts.isFunctionDeclaration(node) && node.name?.text === 'GarminCard')
assert.ok(card)
const { outputText } = ts.transpileModule(card.getText(file), {
  compilerOptions: { jsx: ts.JsxEmit.React, module: ts.ModuleKind.CommonJS },
})

function harness(api, search = '') {
  const states = []
  const effects = []
  const cleaned = []
  let index = 0
  const context = vm.createContext({
    React, api, t: (text) => text, exports: {}, URLSearchParams,
    window: { location: { search, pathname: '/', hash: '#ajustes/datos' }, history: { replaceState(_s, _t, url) { cleaned.push(url) } } },
    useState(initial) {
      const slot = index++
      if (!(slot in states)) states[slot] = initial
      return [states[slot], (value) => { states[slot] = typeof value === 'function' ? value(states[slot]) : value }]
    },
    useEffect(effect) { effects.push(effect) },
    ConnHead: () => null,
    Icon: () => null,
    Banner: ({ children }) => React.createElement('div', null, children),
    locale: () => 'en-US',
  })
  vm.runInContext(outputText, context)
  const render = () => {
    index = 0
    return context.exports.GarminCard({ onChange() {} })
  }
  const find = (type) => {
    const visit = (node) => {
      if (!node || typeof node !== 'object') return null
      if (node.type === type) return node
      for (const child of React.Children.toArray(node.props?.children)) {
        const found = visit(child)
        if (found) return found
      }
      return null
    }
    return visit(render())
  }
  return {
    async mount() { render(); effects.splice(0).forEach((effect) => effect()); await setImmediate() },
    html: () => renderToStaticMarkup(render()),
    find, cleaned,
  }
}

test('failed initial status offers a working retry instead of permanent loading', async () => {
  let requests = 0
  const card = harness({ get: async () => {
    if (++requests === 1) throw new Error('synthetic HTTP 502')
    return { connected: false, state: 'disconnected' }
  } })
  await card.mount()
  assert.match(card.html(), /synthetic HTTP 502/)
  assert.doesNotMatch(card.html(), /Loading…/)
  assert.match(card.html(), /Retry/)
  await card.find('button').props.onClick()
  assert.equal(requests, 2)
  assert.ok(card.find('form'))
  assert.match(card.html(), /Garmin Connect email/)
  assert.doesNotMatch(card.html(), /synthetic HTTP 502/)
})

test('a rejected code keeps the verification form only while the server retains MFA', async () => {
  let requests = 0
  const card = harness({
    get: async () => { requests++; return { connected: false, needs_mfa: true } },
    post: async () => { throw new Error('synthetic rejected code') },
  })
  await card.mount()
  card.find('form').props.onSubmit({ preventDefault() {} })
  await setImmediate()
  assert.equal(requests, 2)
  assert.match(card.html(), /Verification code/)
  assert.match(card.html(), /synthetic rejected code/)
})

for (const failure of ['profile loading failed', 'Could not save the Garmin session']) {
  test(`consumed MFA after ${failure} returns to credentials`, async () => {
    let pending = true
    const card = harness({
      get: async () => pending ? { connected: false, needs_mfa: true } : { connected: false, state: 'disconnected' },
      post: async () => { pending = false; throw new Error(failure) },
    })
    await card.mount()
    assert.match(card.html(), /Verification code/)
    card.find('form').props.onSubmit({ preventDefault() {} })
    await setImmediate()
    assert.doesNotMatch(card.html(), /Verification code/)
    assert.match(card.html(), /Garmin Connect email/)
    assert.ok(card.html().includes(failure))
  })
}

test('coming back from Garmin finishes the connection once and cleans the address', async () => {
  const sent = []
  const card = harness({
    get: async () => ({ connected: false, state: 'disconnected', connector: true, official: true }),
    post: async (url, body) => { sent.push([url, body]); return { connected: true, state: 'connected', official: true } },
  }, '?garmin_ticket=abc')
  await card.mount()
  await setImmediate()
  assert.equal(JSON.stringify(sent), JSON.stringify([['/api/garmin/confirm', { ticket: 'abc' }]]))
  assert.deepEqual(card.cleaned, ['/#ajustes/datos'])
  assert.match(card.html(), /Garmin connected/)
  assert.match(card.html(), /Disconnect/)
})

test('cancelling on Garmin connects nothing', async () => {
  const card = harness({
    get: async () => ({ connected: false, state: 'disconnected', connector: true, official: true }),
    post: async () => assert.fail('nothing to send'),
  }, '?garmin_error=denied')
  await card.mount()
  await setImmediate()
  assert.match(card.html(), /You did not authorize/)
  assert.match(card.html(), /Connect with Garmin/)
  assert.equal(card.find('form'), null)
})
