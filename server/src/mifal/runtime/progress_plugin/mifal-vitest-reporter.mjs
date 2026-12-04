// vitest reporter that writes live progress to MIFAL_PROGRESS_FILE (issue #303). Never throws.
import { writeFileSync, renameSync } from 'node:fs'
import { basename, relative } from 'node:path'

export default class MifalProgressReporter {
  constructor() {
    this.file = process.env.MIFAL_PROGRESS_FILE
    this.total = null
    this.done = 0
    this.failed = []
    this.current = null
    this.last = 0
    const root = process.env.MIFAL_PROGRESS_ROOT
    const rel = root ? relative(root, process.cwd()) : ''
    const name = rel && !rel.startsWith('..') ? basename(rel) : ''
    this.phase = name ? `${name} tests` : 'tests'
  }
  write(force) {
    try {
      if (!this.file) return
      const now = Date.now()
      if (!force && now - this.last < 500) return
      this.last = now
      const data = {
        phase: this.phase, total: this.total, done: this.done, failed: this.failed.length,
        current: this.current, failures: this.failed.slice(0, 20), updated_at: new Date().toISOString(),
      }
      writeFileSync(`${this.file}.tmp`, JSON.stringify(data))
      renameSync(`${this.file}.tmp`, this.file)
    } catch {
      /* progress never fails a run */
    }
  }
  onTestModuleCollected(module) {
    try {
      let n = 0
      for (const _ of module.children.allTests()) n++
      this.total = (this.total || 0) + n
      this.write(true)
    } catch {
      /* ignore */
    }
  }
  onTestCaseReady(testCase) {
    try {
      this.current = testCase.fullName
      this.write(false)
    } catch {
      /* ignore */
    }
  }
  onTestCaseResult(testCase) {
    try {
      this.done++
      if (testCase.result().state === 'failed') {
        this.failed.push(`${basename(testCase.module.moduleId)} > ${testCase.fullName}`)
      }
      this.current = testCase.fullName
      this.write(false)
    } catch {
      /* ignore */
    }
  }
  onTestRunEnd() {
    this.current = null
    this.write(true)
  }
}
