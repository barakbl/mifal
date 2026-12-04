// jest reporter that writes live progress to MIFAL_PROGRESS_FILE (issue #303). Never throws.
const fs = require('node:fs')
const path = require('node:path')

class MifalProgressReporter {
  constructor() {
    this.file = process.env.MIFAL_PROGRESS_FILE
    this.total = null
    this.done = 0
    this.failed = []
    this.last = 0
    const root = process.env.MIFAL_PROGRESS_ROOT
    const rel = root ? path.relative(root, process.cwd()) : ''
    const name = rel && !rel.startsWith('..') ? path.basename(rel) : ''
    this.phase = name ? `${name} tests` : 'tests'
  }
  write(force, current) {
    try {
      if (!this.file) return
      const now = Date.now()
      if (!force && now - this.last < 500) return
      this.last = now
      const data = {
        phase: this.phase, total: this.total, done: this.done, failed: this.failed.length,
        current: current || null, failures: this.failed.slice(0, 20), updated_at: new Date().toISOString(),
      }
      fs.writeFileSync(`${this.file}.tmp`, JSON.stringify(data))
      fs.renameSync(`${this.file}.tmp`, this.file)
    } catch (e) {
      /* progress never fails a run */
    }
  }
  onRunStart() {
    this.write(true)
  }
  onTestCaseResult(test, result) {
    try {
      if (result.status === 'pending' || result.status === 'todo' || result.status === 'skipped') { this.done++ } else {
        this.done++
        if (result.status === 'failed') this.failed.push(`${path.basename(test.path)} > ${result.fullName}`)
      }
      this.write(false, result.fullName)
    } catch (e) {
      /* ignore */
    }
  }
  onRunComplete() {
    this.write(true)
  }
  getLastError() {}
}
module.exports = MifalProgressReporter
