let ctx: AudioContext | null = null

/** A short shredder buzz made with WebAudio (no file): band-passed noise chopped at about 38 Hz, 0.9 s. Any failure
 *  (no AudioContext, a blocked autoplay) is ignored: the sound is an extra, never a reason to fail a shred. */
export function playShred(): void {
  try {
    const Ctor = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
    if (!Ctor) return
    ctx ??= new Ctor()
    if (ctx.state === 'suspended') void ctx.resume().catch(() => undefined)
    const dur = 0.9
    const t = ctx.currentTime
    const buffer = ctx.createBuffer(1, Math.floor(ctx.sampleRate * dur), ctx.sampleRate)
    const data = buffer.getChannelData(0)
    for (let i = 0; i < data.length; i++) data[i] = Math.random() * 2 - 1
    const src = ctx.createBufferSource()
    src.buffer = buffer
    const band = ctx.createBiquadFilter()
    band.type = 'bandpass'
    band.frequency.setValueAtTime(2600, t)
    band.frequency.linearRampToValueAtTime(1400, t + dur)
    band.Q.value = 0.9
    const chop = ctx.createGain()
    chop.gain.value = 0.5
    const lfo = ctx.createOscillator()
    lfo.frequency.value = 38
    const depth = ctx.createGain()
    depth.gain.value = 0.5
    lfo.connect(depth)
    depth.connect(chop.gain)
    const env = ctx.createGain()
    env.gain.setValueAtTime(0.0001, t)
    env.gain.linearRampToValueAtTime(0.35, t + 0.06)
    env.gain.exponentialRampToValueAtTime(0.0001, t + dur)
    src.connect(band)
    band.connect(chop)
    chop.connect(env)
    env.connect(ctx.destination)
    src.start(t)
    lfo.start(t)
    src.stop(t + dur)
    lfo.stop(t + dur)
  } catch {
    // no sound: the shred goes on
  }
}
