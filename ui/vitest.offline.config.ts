import path from 'node:path'
import { defineConfig } from 'vitest/config'

// Bounded offline source tests. Does not start Playwright, a browser or ASGI.
export default defineConfig({
  resolve: { alias: { '@': path.resolve(import.meta.dirname, 'src') } },
  oxc: { jsx: { runtime: 'automatic' } },
  test: { include: ['src/**/*.test.ts', 'offline/**/*.test.ts'], environment: 'node' },
})
