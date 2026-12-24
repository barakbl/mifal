// Playwright reporter for the phone audit: clears the results of the last run when the audit is about to run, then
// writes report.json, areas.md and the contact sheet, and fails the run when a known failure no longer happens.
import fs from 'node:fs'
import type { FullResult, Reporter, Suite, TestCase, TestResult } from '@playwright/test/reporter'
import { judge, loadKnown } from './phone-audit-rules'
import { PHONE_DIR, RESULTS_DIR, readResults, readSeedNotes, writeReport } from './phone-report'

export default class PhoneAuditReporter implements Reporter {
  private audit = false
  // tests of the rules project (self-test, fold) that failed: they are not page results, so report.json carries them
  private ruleFailures: string[] = []
  // page views of the audit that crashed (screenshot error, goto or seed timeout) and never wrote their result file
  private crashed = new Map<string, string>()
  onTestEnd(test: TestCase, result: TestResult) {
    if (test.parent.project()?.name !== 'phone-audit-webkit-rules') {
      if (!/phone-audit\.spec\.ts$/.test(test.location.file)) return
      const wrote = [...test.annotations, ...((result as { annotations?: { type: string }[] }).annotations ?? [])].some((a) => a.type === 'phone-audit-result')
      if (result.status === 'passed' || result.status === 'skipped' || wrote) this.crashed.delete(test.id)
      else this.crashed.set(test.id, `page view crashed outside the rules: ${test.title}`)
      return
    }
    if (result.status === 'passed' || result.status === 'skipped') return
    this.ruleFailures.push(`${test.location.file.split('/').pop()}: ${test.title}`)
  }
  onBegin(_config: unknown, suite: Suite) {
    this.audit = suite.allTests().some((t) => /phone-audit\.spec\.ts$/.test(t.location.file))
    if (this.audit) {
      fs.rmSync(RESULTS_DIR, { recursive: true, force: true })
      for (const f of ['seed.json', 'seed.json.lock', 'report.json', 'areas.md', 'contact-sheet.html']) fs.rmSync(`${PHONE_DIR}/${f}`, { force: true })
    }
  }
  async onEnd(result: FullResult): Promise<{ status: FullResult['status'] } | undefined> {
    if (!this.audit) return undefined
    this.ruleFailures.push(...this.crashed.values())
    const results = readResults()
    if (results.length === 0) return this.ruleFailures.length > 0 && result.status === 'passed' ? { status: 'failed' } : undefined
    const live = !!process.env.PHONE_AUDIT_URL
    const judged = live ? null : judge(results, loadKnown())
    const notes = readSeedNotes()
    writeReport(results, judged, undefined, notes)
    if (this.ruleFailures.length > 0) {
      const file = `${PHONE_DIR}/report.json`
      fs.writeFileSync(file, JSON.stringify({ ...JSON.parse(fs.readFileSync(file, 'utf8')), ruleFailures: this.ruleFailures }, null, 2))
      this.ruleFailures.forEach((f) => console.log(`  RULES TEST FAILED ${f}`))
    }
    const out = [`phone audit: ${results.length} page views; report: ${PHONE_DIR}/contact-sheet.html`, ...notes.map((n) => `  seed note: ${n}`)]
    if (judged) {
      out.push(`  known failures still happening: ${judged.known.length}`)
      for (const s of judged.stale) out.push(`  STALE ${s}`)
    } else {
      for (const r of results) for (const v of r.violations) out.push(`  ${r.route} | ${r.size} | ${r.theme} | ${v.rule}: ${v.detail}`)
    }
    console.log(out.join('\n'))
    return ((judged && judged.stale.length > 0) || this.ruleFailures.length > 0) && result.status === 'passed' ? { status: 'failed' } : undefined
  }
}
