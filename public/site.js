// Copy buttons and the screenshot lightbox. Without JS the page still reads: the code is selectable and each
// screenshot links to its image.
(() => {
  for (const btn of document.querySelectorAll('button.copy')) {
    const label = btn.textContent
    const live = btn.parentElement.querySelector('.sr')
    btn.addEventListener('click', async () => {
      const code = btn.parentElement.querySelector('code')
      let ok = false
      try {
        await navigator.clipboard.writeText(code.textContent.trim())
        ok = true
      } catch {
        // file:// and old browsers: select the text so Ctrl+C works
        const sel = getSelection()
        const range = document.createRange()
        range.selectNodeContents(code)
        sel.removeAllRanges()
        sel.addRange(range)
        ok = document.execCommand?.('copy') ?? false
      }
      btn.textContent = ok ? 'Copied' : 'Press Ctrl+C'
      btn.dataset.state = ok ? 'copied' : 'manual'
      if (live) live.textContent = ok ? 'Copied to the clipboard' : 'Selected, press Ctrl+C to copy'
      clearTimeout(btn.timer)
      btn.timer = setTimeout(() => { btn.textContent = label; delete btn.dataset.state; if (live) live.textContent = '' }, 2000)
    })
  }

  const box = document.getElementById('lightbox')
  if (!box || typeof box.showModal !== 'function') return
  const view = box.querySelector('.view')
  const title = box.querySelector('.bar p')
  for (const link of document.querySelectorAll('a.shot')) {
    link.addEventListener('click', (e) => {
      e.preventDefault()
      view.replaceChildren(link.querySelector('picture').cloneNode(true))
      view.classList.toggle('is-phone', !!link.closest('.phone'))
      title.textContent = link.dataset.title
      box.showModal()
      box.querySelector('button').focus()
    })
  }
  box.addEventListener('click', (e) => { if (e.target === box) box.close() }) // the backdrop
  box.addEventListener('close', () => view.replaceChildren())
})()
