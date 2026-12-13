// Playwright reporter for the phone audit: clears the results of the last run when the audit is about to run, then
// writes report.json, areas.md and the contact sheet, and fails the run when a known failure no longer happens.
import fs from 'node:fs'
import type { FullResult, Reporter, Suite } from '@playwright/test/reporter'
import { judge, loadKnown } from './phone-audit-rules'
import { PHONE_DIR, RESULTS_DIR, readResults, readSeedNotes, writeReport } from './phone-report'

export default class PhoneAuditReporter implements Reporter {
  private audit = false
  onBegin(_config: unknown, suite: Suite) {
    this.audit = suite.allTests().some((t) => /phone-audit\.spec\.ts$/.test(t.location.file))
    if (this.audit) {
      fs.rmSync(RESULTS_DIR, { recursive: true, force: true })
      for (const f of ['seed.json', 'seed.json.lock', 'report.json', 'areas.md', 'contact-sheet.html']) fs.rmSync(`${PHONE_DIR}/${f}`, { force: true })
    }
  }
  async onEnd(result: FullResult): Promise<{ status: FullResult['status'] } | undefined> {
    if (!this.audit) return undefined
    const results = readResults()
    if (results.length === 0) return undefined
    const live = !!process.env.PHONE_AUDIT_URL
    const judged = live ? null : judge(results, loadKnown())
    const notes = readSeedNotes()
    writeReport(results, judged, undefined, notes)
    const out = [`phone audit: ${results.length} page views; report: ${PHONE_DIR}/contact-sheet.html`, ...notes.map((n) => `  seed note: ${n}`)]
    if (judged) {
      out.push(`  known failures still happening: ${judged.known.length}`)
      for (const s of judged.stale) out.push(`  STALE ${s}`)
    } else {
      for (const r of results) for (const v of r.violations) out.push(`  ${r.route} | ${r.size} | ${r.theme} | ${v.rule}: ${v.detail}`)
    }
    console.log(out.join('\n'))
    return judged && judged.stale.length > 0 && result.status === 'passed' ? { status: 'failed' } : undefined
  }
}
