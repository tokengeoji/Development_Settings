import { assert, mockHost, mountWorker, test } from 'orca/testing'
import * as main from './worker'

test('uses a fixed source and returns a timestamp', async () => {
  const worker = await mountWorker(main, { host: mockHost({}) })
  const data = await worker.request('snapshot')
  assert.equal(typeof data.at, 'number')
  assert.deepEqual(worker.refusals, [])
  await worker.deactivate()
})
