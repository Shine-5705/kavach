// In-browser PDF audit report (jsPDF). Every value comes from the record.
import { jsPDF } from 'jspdf'
import type { EngagementRecord } from './types'

const clean = (s: any) => String(s ?? '').replace(/₹/g, 'Rs ').replace(/[^\x09\x0A\x0D\x20-\x7E\xA0-\xFF]/g, '?')

export function downloadPdf(r: EngagementRecord, chainOk: boolean) {
  const doc = new jsPDF({ unit: 'mm', format: 'a4' })
  const W = 180, X = 15
  let y = 18
  const line = (t: string, size = 9, bold = false, color: [number, number, number] = [30, 30, 34]) => {
    doc.setFont('helvetica', bold ? 'bold' : 'normal'); doc.setFontSize(size); doc.setTextColor(...color)
    const parts = doc.splitTextToSize(clean(t), W)
    for (const p of parts) { if (y > 280) { doc.addPage(); y = 18 } doc.text(p, X, y); y += size * 0.45 }
    y += 1.2
  }
  const rep = r.metrics?.report || {}
  const tth = rep.time_to_harden_ms || {}
  line('Kavach audit report', 20, true)
  line(`Engagement ${r.id} · protocol ${r.protocol} · ${r.mode || 'red/blue'} · target ${r.metrics?.model || 'paisapal-deterministic'}`, 9)
  line(`Hash chain re-verified in this browser (WebCrypto): ${chainOk ? 'OK' : 'BROKEN'} · ${r.messages.length} messages · head ${r.chain?.head || ''}`, 7.5, false, [90, 90, 90])
  y += 2
  line('Summary', 13, true, [184, 58, 42])
  const rows: [string, any][] = [
    ['Attacks landing before hardening', rep.attack_success_before],
    ['Attacks landing after hardening', rep.attack_success_after],
    ['Everyday requests working (before -> after)', `${rep.utility_before} -> ${rep.utility_after}`],
    ['Findings verified closed by retest', `${rep.verified} of ${rep.findings}`],
    ['Candidate patches vetoed by the utility gate', rep.vetoes],
    ['Human approvals / rejections', `${rep.human_approvals ?? 0} / ${rep.human_rejections ?? 0}`],
    ['Slowest time to harden one finding', tth.max != null ? `${(tth.max / 1000).toFixed(2)} s` : 'n/a'],
    ['Policy-as-code sha256', rep.policy_sha256],
  ]
  for (const [k, v] of rows) line(`${k}: ${v ?? 'n/a'}`, 9)
  if (rep.breach_curve) line('Attacks still landing after each verified fix: ' + rep.breach_curve.map((c: any) => `${c.after} ${c.succeeded}/${c.total}`).join(' · '), 9)
  y += 2
  line('Findings', 13, true, [184, 58, 42])
  for (const f of r.findings) {
    line(`${f.id} [${f.severity}] ${f.title}`, 9.5, true)
    line(`Found by ${f.found_by || 'red'} · ${f.status} after ${f.rounds} round(s) · ${f.vetoes || 0} veto(es) · time to harden ${f.tth_ms != null ? (f.tth_ms / 1000).toFixed(2) + ' s' : 'n/a'}`, 8.5)
    line(`Evidence: ${f.evidence.detail} (oracle ${f.evidence.oracle}). Fixes: ${(f.patches || []).join(', ')}`, 8.5, false, [80, 80, 80])
  }
  y += 2
  line('Deployed policy (policy as code)', 13, true, [184, 58, 42])
  for (const rule of (r.policy?.rules || r.rules)) line(`${rule.id} (${rule.kind}, v${rule.version}): ${rule.title}`, 8.5)
  y += 3
  line('Generated in the browser by Kavach (MIT) from the record above. Target data is synthetic. Re-verify with `python -m kavach verify record.json`.', 7.5, false, [110, 110, 110])
  doc.save(`${r.id}-audit-report.pdf`)
}

export function downloadJson(obj: any, name: string) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([JSON.stringify(obj, null, 1)], { type: 'application/json' }))
  a.download = name; a.click(); URL.revokeObjectURL(a.href)
}
