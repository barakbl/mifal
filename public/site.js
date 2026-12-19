// Copy buttons, the carousels (videos and screenshots) and the screenshot lightbox. Without JS the page still reads:
// the code is selectable, each carousel is a row that scrolls, each screenshot links to its image and the play button
// opens the video file.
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

  const reduce = matchMedia('(prefers-reduced-motion: reduce)')

  // Carousels: the videos in the hero and the screenshots. Without JS each is a row that scrolls and snaps; with it,
  // previous and next, an "n / N" counter, the arrow keys and (with data-chips) one named chip per slide.
  for (const root of document.querySelectorAll('[data-carousel]')) {
    const track = root.querySelector('[data-track]')
    const slides = [...track.children]
    const nav = root.querySelector('.carousel-nav')
    let current = -1
    let chips = []
    let chipRow = null
    if (root.hasAttribute('data-chips') && slides.length > 1) {
      chipRow = document.createElement('ul')
      chipRow.className = 'chips'
      chipRow.setAttribute('role', 'list')
      chips = slides.map((slide, i) => {
        const li = document.createElement('li')
        const b = document.createElement('button')
        b.type = 'button'
        b.textContent = slide.dataset.title
        b.addEventListener('click', () => go(i))
        li.append(b)
        chipRow.append(li)
        return b
      })
      root.insertBefore(chipRow, track)
    }
    const mark = (i, scrollChips) => {
      if (i === current) return
      current = i
      slides.forEach((s, k) => { s.inert = k !== i })
      chips.forEach((c, k) => c.setAttribute('aria-current', String(k === i)))
      if (nav) nav.querySelector('.count').textContent = `${i + 1} / ${slides.length}`
      if (scrollChips && chipRow) {
        const c = chips[i]
        chipRow.scrollTo({ left: c.offsetLeft - (chipRow.clientWidth - c.offsetWidth) / 2, behavior: reduce.matches ? 'auto' : 'smooth' })
      }
      root.dispatchEvent(new CustomEvent('slidechange', { detail: i }))
    }
    const nearest = () => {
      let best = 0
      slides.forEach((s, k) => { if (Math.abs(s.offsetLeft - track.scrollLeft) < Math.abs(slides[best].offsetLeft - track.scrollLeft)) best = k })
      return best
    }
    // While a button's scroll glides to its slide, the slides it passes are not picked. The glide ends at scrollend
    // (a timer where the browser has none), and a finger or a wheel on the row takes over at once.
    let target = -1
    let settle = 0
    const settled = () => { clearTimeout(settle); target = -1; mark(nearest(), true) }
    const go = (i) => {
      const n = (i + slides.length) % slides.length
      target = n
      clearTimeout(settle)
      settle = setTimeout(settled, 1200)
      track.scrollTo({ left: slides[n].offsetLeft, behavior: reduce.matches ? 'instant' : 'smooth' })
      mark(n, true)
    }
    track.addEventListener('scrollend', settled)
    for (const type of ['pointerdown', 'wheel']) track.addEventListener(type, () => { if (target >= 0) settled() }, { passive: true })
    // a swipe or a scroll of the row picks the slide nearest to its start
    let tick = 0
    track.addEventListener('scroll', () => {
      cancelAnimationFrame(tick)
      tick = requestAnimationFrame(() => { if (target < 0) mark(nearest(), true) })
    }, { passive: true })
    root.addEventListener('keydown', (e) => {
      if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return
      e.preventDefault()
      go(current + (e.key === 'ArrowRight' ? 1 : -1))
    })
    if (nav && slides.length > 1) {
      nav.hidden = false
      nav.querySelector('.carousel-prev').addEventListener('click', () => go(current - 1))
      nav.querySelector('.carousel-next').addEventListener('click', () => go(current + 1))
    }
    root.carousel = { get current() { return current } }
    mark(0, false)
  }

  // The videos: muted, looping, started once in view after the page has loaded (the poster is the first paint, and
  // preload="none" keeps the film out of the page load), and paused out of view. Reduced motion, Data Saver or a
  // refused autoplay show the play button instead. The pause button stays. Only the visitor's theme is loaded: a
  // browser that ignores <source media> would take the first one.
  const dark = matchMedia('(prefers-color-scheme: dark)').matches
  const saveData = navigator.connection?.saveData === true
  for (const film of document.querySelectorAll('.film')) {
    const video = film.querySelector('video')
    const play = film.querySelector('.film-play')
    const toggle = film.querySelector('.film-toggle')
    const carousel = film.closest('[data-carousel]')
    const index = [...film.parentElement.children].indexOf(film)
    for (const s of video.querySelectorAll('source')) if (!!s.getAttribute('media') !== dark) s.remove()
    const mp4 = video.querySelector('source[type="video/mp4"]')
    if (mp4) play.href = mp4.getAttribute('src')
    // the films live on the media site (docs/site.md): if none of them loads, the poster stays, without buttons
    video.querySelector('source:last-of-type')?.addEventListener('error', () => film.classList.add('no-video'))
    const auto = !reduce.matches && !saveData
    film.classList.toggle('is-auto', auto)
    let userPaused = false
    let visible = false
    const isCurrent = () => !carousel?.carousel || carousel.carousel.current === index
    const start = () => {
      const p = video.play()
      if (p) p.catch(() => film.classList.remove('is-auto')) // autoplay refused: the play button
    }
    video.addEventListener('playing', () => {
      film.classList.add('is-playing')
      film.classList.remove('is-paused')
      toggle.hidden = false
      toggle.setAttribute('aria-label', 'Pause the video')
    })
    video.addEventListener('pause', () => {
      film.classList.add('is-paused')
      toggle.setAttribute('aria-label', 'Play the video')
    })
    toggle.addEventListener('click', () => {
      if (video.paused) { userPaused = false; start() } else { userPaused = true; video.pause() }
    })
    play.addEventListener('click', (e) => {
      e.preventDefault()
      userPaused = false
      film.classList.add('is-auto')
      start()
    })
    const update = () => {
      if (visible && isCurrent() && film.classList.contains('is-auto') && !userPaused) start()
      else if (!video.paused) video.pause()
    }
    carousel?.addEventListener('slidechange', update)
    const io = new IntersectionObserver(([e]) => { visible = e.isIntersecting; update() }, { threshold: 0.35 })
    const begin = () => io.observe(film)
    if (document.readyState === 'complete') begin()
    else addEventListener('load', begin, { once: true })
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
