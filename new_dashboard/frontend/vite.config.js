import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  envDir: process.env.HARVEST_DEMO_DIR || process.cwd(),
  plugins: [react()],
  server: {
    port: 5173,
    host: '127.0.0.1',
    proxy: {
      '^/(api|prices|auth|me|admin)(/|$|\\?)': {
        target: process.env.HARVEST_PORTAL_PROXY || 'http://127.0.0.1:8001',
        changeOrigin: true,
      },
    },
  },
});
