import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const proxy = {
    '/api': {
      target: env.API_PROXY_TARGET || 'http://127.0.0.1:8001',
      changeOrigin: true,
      rewrite: (path: string) => path.replace(/^\/api(?=\/|$)/, ''),
      // The backend keeps investigation requests open until the report is ready.
      timeout: 0,
      proxyTimeout: 0,
    },
  }
  return { plugins: [react(), tailwindcss()], server: { proxy }, preview: { proxy } }
})
