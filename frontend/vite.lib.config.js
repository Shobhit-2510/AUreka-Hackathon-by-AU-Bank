import { resolve } from 'path';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

/**
 * Library build for the standalone embeddable Web Component (<aura-assistant>),
 * programmatic `initAuraWidget()`, and <script src="aura-widget.js"></script> UMD bundle.
 * Outputs to dist-lib/ separately from the Vercel standalone app build (dist/).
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
    outDir: 'dist-lib',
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
