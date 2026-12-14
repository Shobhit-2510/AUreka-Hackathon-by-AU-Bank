import { resolve } from 'path';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

/**
 * Library build for the standalone embeddable Web Component (<aura-assistant>)
 * and <script src="aura-widget.js"></script> distribution.
 * Bundles React + inline Shadow DOM CSS so host websites need zero external deps.
 */
export default defineConfig({
  plugins: [react()],
  publicDir: false,
  define: {
    'process.env.NODE_ENV': JSON.stringify('production'),
  },
  build: {
    outDir: 'dist/lib',
    emptyOutDir: true,
    lib: {
      entry: resolve(__dirname, 'widget/register.js'),
      name: 'AuraAssistantWidget',
      formats: ['es', 'umd'],
      fileName: (format) => (format === 'umd' ? 'aura-widget.js' : 'aura-widget.es.js'),
    },
    rollupOptions: {
      output: {
        inlineDynamicImports: true,
        exports: 'named',
      },
    },
  },
});
