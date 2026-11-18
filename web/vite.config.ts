import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

const webRoot = fileURLToPath(new URL('.', import.meta.url));

const devProxy = {
  '/api': {
    target: 'http://127.0.0.1:8000',
    changeOrigin: true,
  },
  '/v1': {
    target: 'http://127.0.0.1:8000',
    changeOrigin: true,
  },
  '/docs': {
    target: 'http://127.0.0.1:8000',
    changeOrigin: true,
  },
  '/openapi.json': {
    target: 'http://127.0.0.1:8000',
    changeOrigin: true,
  },
  '/bridge': {
    target: 'ws://127.0.0.1:8765',
    ws: true,
    changeOrigin: true,
    rewrite: (path) => path.replace(/^\/bridge(?=\/|$)/, '') || '/',
  },
};

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '');

  return {
    plugins: [
      tailwindcss(),
      react(),
    ],
    build: {
      outDir: '../frontend/dist',
      emptyOutDir: true,
      sourcemap: mode !== 'production',
      minify: 'esbuild',
      target: 'es2022',
      cssCodeSplit: true,
      rollupOptions: {
        input: {
          workplace: resolve(webRoot, 'index.html'),
          chat: resolve(webRoot, 'chat.html'),
          chat2: resolve(webRoot, 'chat2/index.html'),
        },
        output: {
          manualChunks: (id) => {
            if (id.includes('node_modules')) {
              if (id.includes('react') || id.includes('react-dom') || id.includes('react-router')) {
                return 'vendor';
              }
              if (id.includes('lucide-react') || id.includes('clsx')) {
                return 'ui';
              }
              if (id.includes('d3')) {
                return 'charts';
              }
              if (id.includes('axios') || id.includes('date-fns') || id.includes('clsx')) {
                return 'utils';
              }
              if (id.includes('react-markdown') || id.includes('highlight.js')) {
                return 'markdown';
              }
              return 'vendor';
            }
          },
          chunkFileNames: 'assets/[name]-[hash].js',
          entryFileNames: 'assets/[name]-[hash].js',
          assetFileNames: 'assets/[name]-[hash].[ext]',
        },
      },
      chunkSizeWarningLimit: 1000,
    },
    server: {
      host: '0.0.0.0',
      port: 3000,
      allowedHosts: true,
      proxy: devProxy,
      hmr: {
        overlay: true,
      },
    },
    preview: {
      host: '0.0.0.0',
      port: 4173,
      allowedHosts: true,
      proxy: devProxy,
    },
    resolve: {
      alias: {
        '@': resolve(webRoot, 'src'),
        '@components': resolve(webRoot, 'src/components'),
        '@pages': resolve(webRoot, 'src/pages'),
        '@hooks': resolve(webRoot, 'src/hooks'),
        '@services': resolve(webRoot, 'src/services'),
        '@utils': resolve(webRoot, 'src/utils'),
        '@theme': resolve(webRoot, 'src/theme'),
        '@components/enterprise': resolve(webRoot, 'src/components/enterprise'),
      },
      dedupe: ['react', 'react-dom'],
    },
    define: {
      'process.env': {},
      'import.meta.env.VITE_API_BASE': JSON.stringify(env.VITE_API_BASE || '/api/v1'),
      'import.meta.env.VITE_WS_BASE': JSON.stringify(env.VITE_WS_BASE || 'ws://127.0.0.1:8765'),
    },
    optimizeDeps: {
      include: [
        'react',
        'react-dom',
        'react-router',
        'react-router-dom',
        'zustand',
        'lucide-react',
      ],
    },
    esbuild: {
      logOverride: { 'this-is-undefined-in-esm': 'silent' },
    },
  };
});