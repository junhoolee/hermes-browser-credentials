/// <reference types="vitest/config" />
import path from 'node:path'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

const here = import.meta.dirname

export default defineConfig({
  // The page is served at https://<host>/<token>/ so every asset URL must be relative.
  base: './',
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { '@': path.resolve(here, './src') },
  },
  build: {
    outDir: path.resolve(here, '../browser_credentials/static'),
    emptyOutDir: true,
    // CSP is script-src 'self': no inline polyfill script, no data: URL assets.
    modulePreload: { polyfill: false },
    assetsInlineLimit: 0,
    sourcemap: false,
    // Terser instead of the default oxc minifier. oxc writes every string literal as a
    // template literal, so React's "$!" marker string ends in an exclamation mark followed
    // by a backtick. Hermes' plugin install scan reads that pair as an inline shell snippet
    // and asks the installer to confirm. Terser keeps ordinary quotes; the bundle grows by
    // about 0.3%.
    minify: 'terser',
  },
  test: {
    include: ['src/**/*.test.ts'],
    environment: 'node',
  },
})
