import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Tauri ждёт dev-сервер на фиксированном порту
export default defineConfig({
  plugins: [react()],
  clearScreen: false,
  server: { port: 1420, strictPort: true },
  envPrefix: ['VITE_', 'TAURI_ENV_'],
  build: { target: 'chrome120', outDir: 'dist' },
})
