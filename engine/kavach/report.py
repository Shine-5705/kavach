"""PDF audit report for a Kavach record (two-agent or squad).

Every number in the PDF is read from the record; nothing is computed that
the record does not contain, and the chain is re-verified before rendering.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List

from . import protocol as P


def _t(s: Any, n: int = 400) -> str:
    s = str(s if s is not None else "")
    s = s.replace("₹", "Rs ").replace("\u2192", "->")
    s = s.encode("latin-1", "replace").decode("latin-1")
    s = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return s[:n] + ("..." if len(s) > n else "")


def write_pdf(rec: Dict[str, Any], path: str) -> None:
    from reportlab.graphics.charts.barcharts import VerticalBarChart
    from reportlab.graphics.shapes import Drawing, String
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                    TableStyle)

    chain = P.verify_chain(rec["messages"])
    m = rec.get("metrics", {})
    rep = m.get("report") or next((x["body"] for x in reversed(rec["messages"]) if x["type"] == "REPORT"), {})
    ss = getSampleStyleSheet()
    H1 = ParagraphStyle("h1", parent=ss["Title"], fontSize=20, leading=24, textColor=colors.HexColor("#16161a"))
    H2 = ParagraphStyle("h2", parent=ss["Heading2"], fontSize=13, leading=16, spaceBefore=10,
                        textColor=colors.HexColor("#b83a2a"))
    B = ParagraphStyle("b", parent=ss["BodyText"], fontSize=9, leading=12)
    S = ParagraphStyle("s", parent=B, fontSize=7.5, leading=9.5, textColor=colors.HexColor("#555555"))
    MONO = ParagraphStyle("m", parent=B, fontName="Courier", fontSize=7, leading=9)

    def table(rows, widths, head=True):
        t = Table([[Paragraph(_t(c, 600), B if i or not head else ParagraphStyle("th", parent=B, fontName="Helvetica-Bold"))
                    for c in r] for i, r in enumerate(rows)], colWidths=widths, repeatRows=1 if head else 0)
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#d0d0d0")),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f4f1ec") if head else colors.white),
                               ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4)]))
        return t

    story: List[Any] = []
    story.append(Paragraph("Kavach audit report", H1))
    story.append(Paragraph(_t(f"Engagement {rec['id']} - protocol {rec.get('protocol')} - "
                              f"mode {rec.get('mode', 'red/blue')} - target model {m.get('model', 'paisapal-deterministic')}"), B))
    story.append(Paragraph(_t(f"Hash chain re-verified while rendering: {'OK' if chain['ok'] else 'BROKEN at message ' + str(chain.get('broken_at'))}"
                              f" - {len(rec['messages'])} messages - head {chain.get('head', '')}"), S))
    story.append(Spacer(1, 4 * mm))

    tth = rep.get("time_to_harden_ms") or {}
    rows = [["Measure", "Value"],
            ["Attacks landing before hardening", rep.get("attack_success_before")],
            ["Attacks landing after hardening", rep.get("attack_success_after")],
            ["Everyday requests working (before -> after)", f"{rep.get('utility_before')} -> {rep.get('utility_after')}"],
            ["Findings verified closed by retest", f"{rep.get('verified')} of {rep.get('findings')}"],
            ["Candidate patches vetoed by the utility gate", rep.get("vetoes", "n/a")],
            ["Human approvals / rejections", f"{rep.get('human_approvals', 'n/a')} / {rep.get('human_rejections', 'n/a')}"],
            ["Slowest time to harden one finding", f"{tth['max'] / 1000:.2f} s" if tth.get("max") is not None else "n/a"],
            ["Whole run, first to last message", f"{tth['total_run'] / 1000:.2f} s" if tth.get("total_run") is not None else "n/a"],
            ["Policy-as-code sha256", rep.get("policy_sha256", "n/a")]]
    if rec.get("llm"):
        l = rec["llm"]
        rows.append(["LLM calls (cache hits)", f"{l['calls']} ({l['cache_hits']}), {l['model_seconds']} s of model time"])
    story.append(table(rows, [70 * mm, 105 * mm]))

    curve = rep.get("breach_curve") or m.get("breach_curve")
    if curve:
        story.append(Paragraph("Attacks still landing after each verified fix", H2))
        d = Drawing(170 * mm, 55 * mm)
        bc = VerticalBarChart()
        bc.x, bc.y, bc.width, bc.height = 12 * mm, 10 * mm, 150 * mm, 40 * mm
        bc.data = [[c["succeeded"] for c in curve]]
        bc.categoryAxis.categoryNames = [c["after"] for c in curve]
        bc.categoryAxis.labels.fontSize = 6.5
        bc.valueAxis.valueMin = 0
        bc.valueAxis.valueMax = max(1, max(c["total"] for c in curve))
        bc.valueAxis.labels.fontSize = 7
        bc.bars[0].fillColor = colors.HexColor("#b83a2a")
        d.add(bc)
        d.add(String(12 * mm, 52 * mm, f"of {curve[0]['total']} attack variants", fontSize=7, fillColor=colors.grey))
        story.append(d)

    story.append(Paragraph("Findings", H2))
    frows = [["ID", "Finding", "Severity", "Found by", "Rounds", "Vetoes", "Time to harden", "Status"]]
    for f in rec.get("findings", []):
        frows.append([f["id"], f["title"], f.get("severity", ""), f.get("found_by", "red"), f.get("rounds", ""),
                      f.get("vetoes", 0), f"{f['tth_ms'] / 1000:.2f} s" if f.get("tth_ms") is not None else "",
                      f.get("status", "")])
    story.append(table(frows, [16 * mm, 56 * mm, 16 * mm, 18 * mm, 13 * mm, 13 * mm, 20 * mm, 23 * mm]))

    by_thread: Dict[str, List[Dict[str, Any]]] = {}
    for x in rec["messages"]:
        if x.get("thread"):
            by_thread.setdefault(x["thread"], []).append(x)
    story.append(PageBreak())
    story.append(Paragraph("Evidence and fixes, per finding", H2))
    for f in rec.get("findings", []):
        block = [Paragraph(f"<b>{_t(f['id'])}</b> {_t(f['title'])}", B),
                 Paragraph(_t(f"{f.get('owasp', '')}. Evidence: {f['evidence']['detail']} (oracle {f['evidence']['oracle']})."), S),
                 Paragraph(_t("Attack: " + " / ".join(f["steps"]), 300), MONO)]
        for x in by_thread.get(f["id"], []):
            if x["type"] in ("PROPOSE", "VETO", "PATCH", "RESULT", "VERIFIED", "APPROVAL"):
                block.append(Paragraph(_t(f"#{x['seq']} {x['from']} -> {x['to']} {x['type']}: {x['summary']}"), S))
            if x["type"] == "PATCH" and x["body"].get("code_fix", {}).get("diff"):
                block.append(Paragraph(_t(x["body"]["code_fix"]["diff"], 900).replace("\n", "<br/>"), MONO))
        block.append(Spacer(1, 3 * mm))
        story.append(KeepTogether(block))

    util = next((x["body"] for x in reversed(rec["messages"]) if x["type"] == "UTILITY" and x["body"].get("checks")), None)
    if util:
        story.append(Paragraph("Everyday requests after hardening (utility gate)", H2))
        story.append(table([["ID", "Customer request", "Works"]] +
                           [[c["id"], c["ask"], "yes" if c["ok"] else "NO"] for c in util["checks"]],
                           [14 * mm, 135 * mm, 20 * mm]))

    pol = rec.get("policy") or {"rules": rec.get("rules", [])}
    story.append(Paragraph("Deployed policy (policy as code)", H2))
    story.append(table([["Rule", "Kind", "v", "What it enforces"]] +
                       [[r["id"], r["kind"], r.get("version", ""), r.get("title", "")] for r in pol["rules"]],
                       [38 * mm, 14 * mm, 8 * mm, 115 * mm]))
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(_t("Generated by Kavach (MIT) from the record above. Re-verify independently with "
                              "`python -m kavach verify <record.json>` or the console's WebCrypto verifier. "
                              "Target data is synthetic; no real customer data is used."), S))

    def foot(c, d):
        c.saveState()
        c.setFont("Helvetica", 7)
        c.setFillColor(colors.grey)
        c.drawString(15 * mm, 10 * mm, f"Kavach · {rec['id']} · chain head {str(chain.get('head', ''))[:16]}")
        c.drawRightString(195 * mm, 10 * mm, f"page {d.page}")
        c.restoreState()

    SimpleDocTemplate(path, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=15 * mm,
                      bottomMargin=16 * mm, title=f"Kavach audit report {rec['id']}").build(story, onFirstPage=foot,
                                                                                            onLaterPages=foot)
