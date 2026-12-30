import { readFileSync } from 'node:fs'
import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const apiProxyTarget = env.VITE_API_PROXY_TARGET ?? 'http://127.0.0.1:8000'
  const keyFile = process.env.MME_LOCAL_PROXY_KEY_FILE

  return {
    plugins: [react()],
    server: {
      host: '127.0.0.1',
      port: 5173,
      headers: { 'X-Frame-Options': 'DENY', 'Content-Security-Policy': "frame-ancestors 'none'" },
      fs: {
        strict: true,
        allow: [process.cwd()],
        deny: ['.env', '.env.*', '*.{crt,pem,key}', '**/.git/**', '**/data/private/**', '**/run/mme/**'],
      },
      watch: {
        usePolling: env.CHOKIDAR_USEPOLLING === 'true',
      },
      proxy: {
        '/api': {
          target: apiProxyTarget,
          // Preserve the browser's actual Host and Origin for the API.
          changeOrigin: false,
          configure(proxy) {
            proxy.on('proxyReq', (upstream, request) => {
              upstream.removeHeader('X-MME-Local-Proxy')
              if (keyFile) {
                // Docker publishes this proxy on the host's loopback only.
                // Re-read after API restarts. No browser can supply this key.
                try {
                  const key = readFileSync(keyFile, 'ascii').trim()
                  if (/^[A-Za-z0-9_-]{43}$/.test(key)) upstream.setHeader('X-MME-Local-Proxy', key)
                } catch {
                  // Password-only deployments do not create a key.
                }
              } else if (!['127.0.0.1', '::1', '::ffff:127.0.0.1'].includes(request.socket.remoteAddress ?? '')) {
                // A manual --host override must not turn remote traffic into
                // a loopback request when Vite and the API run on one host.
                upstream.setHeader('X-MME-Remote', '1')
              }
            })
          },
        },
      },
    },
  }
})
