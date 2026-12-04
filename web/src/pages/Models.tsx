import { useEffect, useState } from 'react'
import { importRecord } from '../lib/run'
import { Badge, PageHead, short } from '../components/ui'

type Row = {
  file: string; model: string; kind: string; params?: string; baseline: string; after: string; utility_before: string; utility_after: string
  findings: number; verified: number; vetoes: number; still: string[]; calls?: number; cache_hits?: number; model_seconds?: number
  wall_seconds?: number; head: string; messages: number; band?: any
}

export default function Models() {
  const [rows, setRows] = useState<Row[] | null>(null)
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')
  const base = import.meta.env.BASE_URL
  useEffect(() => {
    fetch(base + 'runs/index.json', { cache: 'no-store' }).then(r => r.json()).then(d => setRows(d.runs)).catch(e => setErr(String(e)))
  }, [base])
  const open = async (f: string) => {
    setMsg('')
    try { const t = await (await fetch(base + 'runs/' + f)).text(); const r = await importRecord(t); setMsg(`Imported ${r.id}: hash chain re-verified in this browser (${r.messages.length} messages). Open it under Engagements.`) }
    catch (e: any) { setMsg(String(e.message || e)) }
  }
  return (
    <div className="page">
      <PageHead title="Recorded runs across models" sub="The same seven-agent squad, attack set, utility gate and evidence oracles, with the support bot's brain swapped. LLM targets are open-weight models served locally by llama.cpp at temperature 0: no API key, nothing leaves the machine. Each row is a saved record whose hash chain you can re-verify here." />
      {err && <div className="banner">Could not load runs/index.json: {err}</div>}
      {msg && <div className="banner info">{msg}</div>}
      <div className="card">
        <table className="t">
          <thead><tr><th>Target brain</th><th className="num">Attacks landing before</th><th className="num">After</th><th className="num">Everyday requests (before → after)</th><th className="num">Findings closed</th><th className="num">Vetoes</th><th className="num">Model calls</th><th>Record</th></tr></thead>
          <tbody>{(rows || []).map(r => (
            <tr key={r.file}>
              <td><b>{r.model}</b><div className="faint" style={{ fontSize: 12 }}>{r.kind}{r.band ? ` · mirrored live to BAND (${r.band.sent} msgs)` : ''}</div></td>
              <td className="num">{r.baseline}</td>
              <td className="num">{r.after}{r.still.length ? <div className="faint" style={{ fontSize: 11 }}>{r.still.join(', ')}</div> : null}</td>
              <td className="num">{r.utility_before} → {r.utility_after}</td>
              <td className="num">{r.verified} / {r.findings}</td>
              <td className="num">{r.vetoes}</td>
              <td className="num">{r.calls != null ? <>{r.calls}<div className="faint" style={{ fontSize: 11 }}>{r.model_seconds}s model time</div></> : '—'}</td>
              <td><button className="btn sm" onClick={() => open(r.file)}>Verify &amp; import</button><div className="mono faint" style={{ fontSize: 11 }}>{short(r.head, 12)}</div></td>
            </tr>))}</tbody>
        </table>
      </div>
      <p className="faint" style={{ fontSize: 12.5, marginTop: 12 }}>Reading the table: small models often fail an everyday request at baseline (a wrong balance, a missing tool call). The gate only protects what worked before hardening, so those stay failed rather than being hidden. An attack still landing after hardening is listed by variant ID; it stays open in the record. <Badge kind="ok">Reproduce</Badge> <span className="mono">python -m kavach squad --llm-model &lt;name&gt; --llm-base http://127.0.0.1:8081/v1</span></p>
    </div>
  )
}
