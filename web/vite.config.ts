import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react()],
  // The hub serves the built app, so it goes straight into the Python package.
  build: { outDir: '../server/growwell/web', emptyOutDir: true, target: 'es2022', manifest: true, chunkSizeWarningLimit: 800 },
  server: { proxy: { '/api': { target: 'http://localhost:8080', ws: true } } },
})
