// Visit counts (docs/site.md, "Analytics"): Google Analytics 4 in Consent Mode with every kind of storage denied, for
// every visitor. Nothing is stored on the device (no cookies), so there is no consent banner: Google gets cookieless
// pings and models the visits from them. Only on the published site: a local copy, file:// or a preview loads nothing.
(() => {
  const ID = 'G-SB7Z6G0GP7'
  if (!['mifal.app', 'www.mifal.app', 'barakbl.github.io'].includes(location.hostname)) return
  window.dataLayer = window.dataLayer || []
  // gtag queues the arguments object itself, not an array
  function gtag() { window.dataLayer.push(arguments) }
  gtag('consent', 'default', { analytics_storage: 'denied', ad_storage: 'denied', ad_user_data: 'denied', ad_personalization: 'denied' })
  gtag('set', 'ads_data_redaction', true)
  gtag('js', new Date())
  gtag('config', ID)
  const s = document.createElement('script')
  s.async = true
  s.src = `https://www.googletagmanager.com/gtag/js?id=${ID}`
  document.head.appendChild(s)
})()
