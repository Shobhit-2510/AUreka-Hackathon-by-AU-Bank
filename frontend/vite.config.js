import { resolve } from 'path';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      '@aura-runtime-defaults': resolve(__dirname, 'src/config/runtimeDefaults.js'),
    },
  },
  define: {
    __AURA_WIDGET_BUILD__: JSON.stringify(false),
  },
  server: {
    port: 5173,
    open: false,
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: './src/test/setupTests.js',
    css: true,
  },
});
