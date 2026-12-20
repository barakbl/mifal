// Visit counts (docs/site.md, "Analytics"): GoatCounter, which counts page views without cookies or any other storage
// on the device, so there is no consent banner. Only on the published site: a local copy, file:// or a preview loads
// nothing.
(() => {
  const CODE = 'mifal'
  if (!['mifal.app', 'www.mifal.app', 'barakbl.github.io'].includes(location.hostname)) return
  const s = document.createElement('script')
  s.async = true
  s.dataset.goatcounter = `https://${CODE}.goatcounter.com/count`
  s.src = 'https://gc.zgo.at/count.js'
  document.head.appendChild(s)
})()
