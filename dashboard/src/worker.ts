import type { OrcaWorkerApi } from 'orca/worker'
import { readFile } from 'node:fs/promises'
import { homedir } from 'node:os'
import { join } from 'node:path'

export default function activate(orca: OrcaWorkerApi): void {
  orca.panels.handle('snapshot', async () => {
    try {
      const file = join(homedir(), '.local', 'state', 'devctl', 'dashboard.json')
      const data = JSON.parse(await readFile(file, 'utf8'))
      if (!Number.isFinite(data.at) || !data.sections) throw Error()
      return { at: data.at, sections: data.sections }
    } catch {
      return { at: 0, sections: {} }
    }
  })
}
