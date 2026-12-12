import { assert, mockHost, mount, test } from 'orca/testing'
import * as panel from './panel'

test('refreshes the local view', async () => {
  let count = 0
  const host = mockHost({
    requests: { snapshot: () => ({ at: 1, sections: { Tasks: [String(++count)] } }) }
  })
  const view = await mount(panel, { host })
  await view.press({ text: '새로 고침' })
  assert.equal(count, 2)
  assert.deepEqual(view.errors, [])
  assert.deepEqual(view.refusals, [])
  await view.unmount()
})
