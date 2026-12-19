import { resolve } from 'path';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

/**
 * Optional subpath build for future WebSocket/WebRTC voice modules (`aureka-ai-assistant/voice`),
 * keeping disconnected real-time voice code out of the default widget runtime.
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
    outDir: 'dist-lib/voice',
    emptyOutDir: true,
    lib: {
      entry: resolve(__dirname, 'src/voiceEntry.js'),
      name: 'AuraAssistantVoice',
      formats: ['es', 'cjs'],
      fileName: (format) => (format === 'es' ? 'aura-voice.js' : 'aura-voice.cjs'),
    },
    rollupOptions: {
      external: [/^react($|\/)/, /^react-dom($|\/)/, /^lucide-react($|\/)/],
      output: {
        exports: 'named',
      },
    },
  },
});
