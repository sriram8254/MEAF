import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      // Keep the Streamlit UI behind the same browser origin as MEAF. The
      // Streamlit process still runs locally on 8501, but users only navigate
      // to http://localhost:5173/application-migration/.
      '/application-migration': {
        target: 'http://127.0.0.1:8501',
        changeOrigin: true,
        ws: true,
      },
    },
  },
});
