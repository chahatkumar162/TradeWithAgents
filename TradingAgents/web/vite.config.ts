import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'

export default defineConfig(({ mode }) => {
  // The API key is read here, in Node, and added by the proxy; it never reaches the browser bundle.
  const env = loadEnv(mode, '..', '')
  const key = (env.TRADINGAGENTS_API_KEY ?? '').trim()
  const host = (env.TRADINGAGENTS_API_HOST ?? '').trim() || '127.0.0.1'
  const port = (env.TRADINGAGENTS_API_PORT ?? '').trim() || '8000'
  const proxy = {
    '/api': {
      target: `http://${host}:${port}`,
      ws: true,
      headers: key ? { Authorization: `Bearer ${key}` } : {},
    },
  }
  return {
    plugins: [react()],
    server: { proxy },
    preview: { proxy },
  }
})
