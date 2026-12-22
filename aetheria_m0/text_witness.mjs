import { createHash } from 'node:crypto'
import { closeSync, fsyncSync, linkSync, openSync, unlinkSync, writeSync } from 'node:fs'
import { dirname } from 'node:path'

export function syncDirectory(path) {
  const fd = openSync(path, 'r')
  try { fsyncSync(fd) } finally { closeSync(fd) }
}

function artifact(path) {
  const fd = openSync(path, 'wx', 0o600)
  const hash = createHash('sha256')
  let size = 0
  let closed = false
  return {
    write(data) {
      const bytes = Buffer.from(data)
      for (let at = 0; at < bytes.length;) {
        const written = writeSync(fd, bytes, at)
        if (!written) throw Error('short_witness_write')
        at += written
      }
      size += bytes.length
      hash.update(bytes)
    },
    descriptor() { return { bytes:size, sha256:hash.copy().digest('hex') } },
    seal() {
      try { fsyncSync(fd) } finally { this.close() }
      return { bytes:size, sha256:hash.digest('hex') }
    },
    close() {
      if (!closed) {
        closed = true
        closeSync(fd)
      }
    },
  }
}

export class Witness {
  constructor(prefix, payload) {
    this.prefix = prefix
    this.files = {}
    this.openFiles = []
    try { this.capture('request.json', payload) }
    catch (error) { this.close(); throw error }
  }

  capture(name, raw) {
    const file = artifact(this.prefix + '.' + name)
    this.openFiles.push(file)
    file.write(raw)
    this.files[name] = file.descriptor()
  }

  openBody(name) {
    this.body = artifact(this.prefix + '.' + name)
    this.bodyName = name
    this.openFiles.push(this.body)
  }

  close() {
    for (const file of this.openFiles) file.close()
  }

  seal(marker, proof) {
    // A consumer can finish at message_stop without reading transport EOF.
    if (this.rawPrefix) this.capture('prefix.json', JSON.stringify({parts: this.rawPrefix}))
    if (this.body) this.files[this.bodyName] = this.body.descriptor()
    for (const file of this.openFiles) file.seal()
    syncDirectory(dirname(this.prefix))
    const temp = artifact(marker + '.tmp')
    try {
      temp.write(JSON.stringify({ ...proof, files:this.files }))
      temp.seal()
    } finally { temp.close() }
    // Same-directory atomic publication without overwriting an earlier marker.
    linkSync(marker + '.tmp', marker)
    try { syncDirectory(dirname(marker)) }
    catch (error) {
      unlinkSync(marker)
      throw error
    }
    // The marker is already durable. Cleanup can only leave an inert temp link.
    try { unlinkSync(marker + '.tmp') } catch {}
  }
}
