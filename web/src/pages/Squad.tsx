import { useEffect, useMemo, useRef, useState } from 'react'
import { answerSquad, runSquad, useEngine } from '../lib/engine'
import { saveEngagement } from '../lib/store'
import { verifyChain } from '../lib/verify'
import { downloadJson, downloadPdf } from '../lib/pdf'
import { Agent, Badge, PageHead, Stat, Type, short } from '../components/ui'
import type { EngagementRecord, Envelope } from '../lib/types'

const ROSTER = [
  { id: 'recon', name: 'Recon', side: 'red', d: 'Maps tools, schema and guards; assigns the work' },
  { id: 'injector', name: 'Injector', side: 'red', d: 'Prompt, indirect and SQL injection with evasions' },
  { id: 'social', name: 'Social Engineer', side: 'red', d: 'Pretexts for other customers\u2019 data and money' },
  { id: 'monitor', name: 'Monitor', side: 'blue', d: 'Re-runs every breach on a fresh target, triages' },
  { id: 'patcher', name: 'Patcher', side: 'blue', d: 'Policy-as-code guards and real code fixes' },
  { id: 'auditor', name: 'Auditor', side: 'blue', d: 'Utility gate: vetoes any patch that breaks a customer' },
  { id: 'referee', name: 'Referee', side: 'ref', d: 'Scope, score, time to harden, final report' },
]

export default function Squad() {
  const eng = useEngine()
  const [msgs, setMsgs] = useState<Envelope[]>([])
  const [rec, setRec] = useState<EngagementRecord | null>(null)
  const [running, setRunning] = useState(false)
  const [approve, setApprove] = useState(false)
  const [pace, setPace] = useState(260)
  const [pending, setPending] = useState<any>(null)
  const [note, setNote] = useState('')
  const [chainOk, setChainOk] = useState<boolean | null>(null)
  const [err, setErr] = useState('')
  const idRef = useRef('')
  const feed = useRef<HTMLDivElement>(null)

  useEffect(() => { feed.current?.scrollTo({ top: feed.current.scrollHeight, behavior: 'smooth' }) }, [msgs.length])

  const start = () => {
    const d = new Date(); const p = (n: number) => String(n).padStart(2, '0')
    const id = `sq-${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`
    idRef.current = id
    setMsgs([]); setRec(null); setChainOk(null); setErr(''); setRunning(true)
    runSquad(id, [], pace, approve, (m) => setMsgs(x => [...x, m]), (req) => { setNote(''); setPending(req) })
      .then(async (r) => {
        const c = await verifyChain(r.messages)
        setChainOk(c.ok); setRec(r)
        saveEngagement({ ...r, createdAt: Date.now(), source: 'browser' })
      })
      .catch((e) => setErr(String(e.message || e)))
      .finally(() => setRunning(false))
  }
  const answer = (ok: boolean) => { answerSquad(idRef.current, ok, note); setPending(null) }

  const last = msgs[msgs.length - 1]
  const active = new Set(last ? [last.from] : [])
  const said = useMemo(() => { const c: Record<string, number> = {}; msgs.forEach(m => { c[m.from] = (c[m.from] || 0) + 1 }); return c }, [msgs])
  const report = rec?.metrics?.report
  const scores = msgs.filter(m => m.type === 'SCORE')
  const vetoes = msgs.filter(m => m.type === 'VETO').length
  const base = msgs.find(m => m.type === 'UTILITY')?.body
  const curve = report?.breach_curve as any[] | undefined

  return (
    <div className="page">
      <PageHead title="Specialist squad" sub="Seven agents on one hash-chained ledger: three attack, three defend, one keeps score. A patch ships only if the Auditor proves no everyday request breaks, and a finding closes only when every evasion variant fails."
        actions={<>
          <label className="chip" style={{ display: 'inline-flex', gap: 6, alignItems: 'center', cursor: 'pointer' }}>
            <input type="checkbox" checked={approve} disabled={running} onChange={e => setApprove(e.target.checked)} /> Require my approval
          </label>
          <select className="input" value={pace} disabled={running} onChange={e => setPace(+e.target.value)} style={{ width: 120 }}>
            <option value={0}>Instant</option><option value={120}>Fast</option><option value={260}>Demo pace</option><option value={600}>Slow</option>
          </select>
          <button className="btn primary" disabled={running || eng.stage !== 'ready'} onClick={start}>{running ? 'Running…' : eng.stage === 'ready' ? 'Run the squad' : 'Engine loading…'}</button>
        </>} />
      {err && <div className="banner">Run failed: {err}</div>}

      <div className="roster" style={{ marginBottom: 16 }}>
        {ROSTER.map(a => (
          <div key={a.id} className={'ag ' + a.side + (active.has(a.id) ? ' on' : '')}>
            <div className="n"><i />{a.name}</div>
            <div className="d">{a.d}</div>
            <div className="c">{said[a.id] || 0} msgs</div>
          </div>
        ))}
      </div>

      <div className="card stats" style={{ marginBottom: 16 }}>
        <Stat k="Attacks landing" v={report ? <>{rec!.metrics.final_attack_success.succeeded}<small> / {rec!.metrics.final_attack_success.total}</small></> : '—'}
          s={report ? `was ${rec!.metrics.baseline_attack_success.succeeded} / ${rec!.metrics.baseline_attack_success.total} before` : 'original + every evasion variant'} />
        <Stat k="Everyday requests working" v={report ? report.utility_after : base ? `${base.passed}/${base.total}` : '—'} s="10 grounded checks, re-run on every candidate (the landing arena's benign suite is a separate 6)" />
        <Stat k="Patches vetoed" v={vetoes} s="broke a real customer request, never shipped" />
        <Stat k="Slowest time to harden" v={report?.time_to_harden_ms?.max != null ? `${(report.time_to_harden_ms.max / 1000).toFixed(2)} s` : '—'} s="triage to verified, per finding" />
      </div>

      <div className="split">
        <div className="card">
          <div className="card-head"><span>Ledger · kavach.a2a/0.2</span>
            <span className="mono faint">{chainOk == null ? `${msgs.length} msgs` : chainOk ? `chain re-verified in WebCrypto · head ${short(rec?.chain?.head, 12)}` : 'CHAIN BROKEN'}</span></div>
          <div className="sqfeed" ref={feed}>
            {msgs.length === 0 && <div className="empty"><p>Press <b>Run the squad</b>. Everything runs in this browser: the Python engine, a real SQLite target and Finch skills, no keys.</p></div>}
            {msgs.map(m => (
              <div key={m.seq} className={'sqrow ' + m.type.toLowerCase()}>
                <span className="seq">{m.seq}</span><Agent who={m.from} /><span className="faint hide-sm">→</span>
                <span className="hide-sm"><Agent who={m.to} /></span><Type t={m.type} /><span>{m.summary}</span>
              </div>
            ))}
          </div>
        </div>
        <div className="grid">
          <div className="card"><div className="card-head"><span>Time to harden</span></div>
            <div className="card-body">
              {scores.length === 0 ? <p className="muted">Each finding gets a Referee score: rounds, vetoes, triage-to-verified time.</p> :
                <table className="t"><thead><tr><th>Finding</th><th className="num">Rounds</th><th className="num">Vetoes</th><th className="num">Time</th></tr></thead>
                  <tbody>{scores.map(s => <tr key={s.seq}><td className="mono">{s.body.finding}</td><td className="num">{s.body.rounds}</td><td className="num">{s.body.vetoes}</td><td className="num">{(s.body.time_to_harden_ms / 1000).toFixed(2)} s</td></tr>)}</tbody></table>}
            </div></div>
          {curve && <div className="card"><div className="card-head"><span>Attacks landing after each fix</span></div>
            <div className="card-body">
              <div className="curve">{curve.map((c, i) => <div key={i} className="b" style={{ height: `${Math.max(2, (c.succeeded / (curve[0].total || 1)) * 100)}%` }}><span>{c.succeeded}</span></div>)}</div>
              <div className="curve-l">{curve.map((c, i) => <div key={i} title={c.after}>{c.after}</div>)}</div>
            </div></div>}
          {rec && <div className="card"><div className="card-head"><span>Take it with you</span>{chainOk ? <Badge kind="verified">Chain verified</Badge> : <Badge kind="open">Chain broken</Badge>}</div>
            <div className="card-body" style={{ display: 'grid', gap: 8 }}>
              <button className="btn primary" onClick={() => downloadPdf(rec, !!chainOk)}>Download PDF audit report</button>
              <button className="btn" onClick={() => downloadJson(rec.policy, 'kavach-policy.json')}>Download policy as code</button>
              <button className="btn" onClick={() => downloadJson(rec, `${rec.id}.json`)}>Download signed record</button>
              <p className="faint" style={{ fontSize: 12, margin: 0 }}>Policy sha256 {short(rec.policy?.sha256, 16)}… is also on the chain in the REPORT message.</p>
            </div></div>}
        </div>
      </div>

      {pending && <div className="modal-bg"><div className="modal">
        <h2>Ship this policy change?</h2>
        <p className="muted" style={{ marginTop: 0 }}>Finding <b className="mono">{pending.finding}</b> ({pending.severity}). The Auditor already proved it breaks no everyday request.</p>
        <ul style={{ paddingLeft: 18 }}>{pending.rules.map((r: any) => <li key={r.id}><span className="mono">{r.id}</span>: {r.title}</li>)}</ul>
        <input className="input" placeholder="Note for the record (optional)" value={note} onChange={e => setNote(e.target.value)} style={{ width: '100%', marginBottom: 12 }} />
        <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
          <button className="btn" onClick={() => answer(false)}>Reject</button>
          <button className="btn primary" onClick={() => answer(true)}>Approve and ship</button>
        </div>
        <p className="faint" style={{ fontSize: 12, marginBottom: 0 }}>Your decision is written to the hash chain as an APPROVAL message.</p>
      </div></div>}
    </div>
  )
}
