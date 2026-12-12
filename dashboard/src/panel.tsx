import { atom, Badge, Button, Heading, plugin, read, Row, set, Stack, Text } from 'orca'
import type { Snapshot } from './protocol'

const state = atom<Snapshot>({ at: 0, sections: {} })

async function reload() {
  set(state, await plugin.request('snapshot'))
}

export function setup(): void {
  void reload()
}

export default function Panel() {
  const data = read(state)
  return (
    <Stack gap="md">
      <Row justify="between">
        <Heading>Devctl</Heading>
        <Button onPress={reload}>새로 고침</Button>
      </Row>
      <Text muted size="xs">
        {data.at ? new Date(data.at * 1000).toISOString() : 'unknown · devctl status 실행'}
      </Text>
      {Object.entries(data.sections).map(([title, rows]) => (
        <Stack gap="xs" key={title}>
          <Badge tone="accent">{title}</Badge>
          {(rows.length ? rows : ['—']).map((line, i) => <Text key={i}>{line}</Text>)}
        </Stack>
      ))}
    </Stack>
  )
}
