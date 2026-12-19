import { resolve } from 'path';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

/**
 * Library build for React consumers (`import { AuraChatWidget } from 'aureka-ai-assistant/react'`).
 * Externalizes React and ReactDOM to prevent duplicate React instances in host React apps.
 */
export default defineConfig({
  plugins: [react()],
  publicDir: false,
  resolve: {
    alias: {
      '@aura-runtime-defaults': resolve(__dirname, 'src/config/widgetDefaults.js'),
    },
  },
  define: {
    'process.env.NODE_ENV': JSON.stringify('production'),
    __AURA_WIDGET_BUILD__: JSON.stringify(true),
  },
  build: {
    outDir: 'dist-lib/react',
    emptyOutDir: true,
    lib: {
      entry: resolve(__dirname, 'src/reactEntry.js'),
      name: 'AuraAssistantReact',
      formats: ['es', 'cjs'],
      fileName: (format) => (format === 'es' ? 'aura-react.js' : 'aura-react.cjs'),
    },
    rollupOptions: {
      external: [/^react($|\/)/, /^react-dom($|\/)/, /^lucide-react($|\/)/],
      output: {
        exports: 'named',
        globals: {
          react: 'React',
          'react-dom': 'ReactDOM',
          'react-dom/client': 'ReactDOM',
          'lucide-react': 'LucideReact',
        },
        assetFileNames: (assetInfo) =>
          assetInfo.name?.endsWith('.css') ? 'aura-react.css' : assetInfo.name,
      },
    },
  },
});
