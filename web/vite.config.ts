import fs from 'node:fs'
import path from 'node:path'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'
import type { Plugin } from 'vite'

/** The whiteboard's fonts ship with the app (`/excalidraw-assets/fonts/...`) instead of loading from a CDN. */
function excalidrawFonts(): Plugin {
  const dir = path.resolve(__dirname, 'node_modules/@excalidraw/excalidraw/dist/prod/fonts')
  const files = (d: string): string[] =>
    fs.readdirSync(d, { withFileTypes: true }).flatMap((e) => (e.isDirectory() ? files(path.join(d, e.name)) : [path.join(d, e.name)]))
  return {
    name: 'excalidraw-fonts',
    configureServer(server) {
      server.middlewares.use('/excalidraw-assets/fonts', (req, res, next) => {
        const file = path.join(dir, decodeURIComponent((req.url ?? '').split('?')[0]))
        if (!file.startsWith(dir + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) return next()
        res.setHeader('Content-Type', 'font/woff2')
        fs.createReadStream(file).pipe(res)
      })
    },
    generateBundle() {
      for (const file of files(dir)) {
        this.emitFile({ type: 'asset', fileName: `excalidraw-assets/fonts/${path.relative(dir, file)}`, source: fs.readFileSync(file) })
      }
    },
  }
}

export default defineConfig({
  plugins: [react(), tailwindcss(), excalidrawFonts()],
  resolve: { alias: { '@': path.resolve(__dirname, './src') } },
  server: {
    port: 5173,
    proxy: { '/api': { target: process.env.MIFAL_API ?? 'http://127.0.0.1:8765', changeOrigin: false } }, // Host stays the page's own (localhost:5173): the owner cookie needs Origin == Host. Connect with `mifal open --url http://localhost:5173`
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
    // multi-step `userEvent` tests take more than the 5 s default when the machine is busy
    testTimeout: 30_000,
  },
})
