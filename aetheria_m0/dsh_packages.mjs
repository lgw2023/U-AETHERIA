// Resolve the public export from the same locked installation as the selected DSH CLI.
import { createRequire } from 'node:module'
import { realpathSync } from 'node:fs'
import { dirname } from 'node:path'
import { pathToFileURL } from 'node:url'

export function publicPackage(cli, name) {
  const locate = createRequire(cli)
  const modules = dirname(dirname(dirname(dirname(cli))))
  const entry = realpathSync(locate.resolve(name))
  if (!entry.startsWith(modules + '/')) throw Error('package_outside_runtime')
  return import(pathToFileURL(entry).href)
}
