import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: { assetsInlineLimit: 0 }, // our security policy blocks fonts written into the CSS
  server: { port: 5173, strictPort: true, proxy: { '/api': 'http://127.0.0.1:5050' } },
})
