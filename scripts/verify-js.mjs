// Re-verify run records with the console's own canonical() + SHA-256 (as in web/src/lib/verify.ts).
import { readFileSync } from 'node:fs'
import { createHash } from 'node:crypto'
const canonical = (v) => {
  if (v === null || typeof v !== 'object') return JSON.stringify(v)
  if (Array.isArray(v)) return '[' + v.map(canonical).join(',') + ']'
  return '{' + Object.keys(v).sort().map(k => JSON.stringify(k) + ':' + canonical(v[k])).join(',') + '}'
}
let bad = 0
for (const f of process.argv.slice(2)) {
  const r = JSON.parse(readFileSync(f, 'utf8'))
  if (!r.messages) continue
  let prev = '0'.repeat(64), ok = true, at = 0
  for (const [i, m] of r.messages.entries()) {
    const { hash, ...rest } = m
    if (rest.prev !== prev || createHash('sha256').update(canonical(rest)).digest('hex') !== hash) { ok = false; at = i + 1; break }
    prev = hash
  }
  console.log(`${ok ? 'OK    ' : 'BROKEN'} ${f}${ok ? '' : ' at ' + at}`)
  if (!ok) bad++
}
process.exit(bad ? 1 : 0)
