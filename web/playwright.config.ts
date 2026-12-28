import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './tests',
  workers: 1,
  timeout: 150_000,
  use: {
    actionTimeout: 8000,
    channel: 'chrome',
    baseURL: 'http://127.0.0.1:8765',
    viewport: {width: 1280, height: 800},
    reducedMotion: 'reduce',
  },
})
