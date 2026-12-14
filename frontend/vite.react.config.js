import { resolve } from 'path';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

/**
 * Library build for direct React consumers (`import AuraAssistantApp from 'aura-chatbot/react'`).
 * Externalizes React and ReactDOM to prevent duplicate React instances in host React apps.
 */
export default defineConfig({
  plugins: [react()],
  publicDir: false,
  build: {
    outDir: 'dist/react',
    emptyOutDir: true,
    lib: {
      entry: resolve(__dirname, 'src/reactEntry.js'),
      name: 'AuraAssistantReact',
      formats: ['es', 'cjs'],
      fileName: (format) => (format === 'es' ? 'aura-react.js' : 'aura-react.cjs'),
    },
    rollupOptions: {
      external: ['react', 'react-dom', 'react/jsx-runtime'],
      output: {
        exports: 'named',
        globals: {
          react: 'React',
          'react-dom': 'ReactDOM',
        },
        assetFileNames: (assetInfo) =>
          assetInfo.name?.endsWith('.css') ? 'aura-react.css' : assetInfo.name,
      },
    },
  },
});
