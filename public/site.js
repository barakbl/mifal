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
  const count = box.querySelector('.count')
  const links = [...document.querySelectorAll('a.shot')]
  let index = 0
  const show = (i) => {
    index = (i + links.length) % links.length
    const link = links[index]
    view.replaceChildren(link.querySelector('picture').cloneNode(true))
    view.classList.toggle('is-phone', !!link.closest('.phone'))
    title.textContent = link.dataset.title
    count.textContent = `${index + 1} / ${links.length}`
  }
  links.forEach((link, i) => {
    link.addEventListener('click', (e) => {
      e.preventDefault()
      show(i)
      box.showModal()
      box.querySelector('.lb-close').focus()
    })
  })
  box.querySelector('.lb-prev').addEventListener('click', () => show(index - 1))
  box.querySelector('.lb-next').addEventListener('click', () => show(index + 1))
  box.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowLeft') { e.preventDefault(); show(index - 1) }
    else if (e.key === 'ArrowRight') { e.preventDefault(); show(index + 1) }
  })
  // swipe: a mostly horizontal drag of more than 50 px
  let start = null
  view.addEventListener('pointerdown', (e) => { start = { x: e.clientX, y: e.clientY } })
  view.addEventListener('pointercancel', () => { start = null })
  view.addEventListener('pointerup', (e) => {
    if (!start) return
    const dx = e.clientX - start.x
    const dy = e.clientY - start.y
    start = null
    if (Math.abs(dx) > 50 && Math.abs(dx) > 2 * Math.abs(dy)) show(dx < 0 ? index + 1 : index - 1)
  })
  box.addEventListener('click', (e) => { if (e.target === box) box.close() }) // the backdrop
  box.addEventListener('close', () => view.replaceChildren())
})()
