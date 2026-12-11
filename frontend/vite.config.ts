import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig(({ mode }) => ({
  base: "./",
  plugins: [
    react(),
    ...(mode === "ports" ? [{
      name: "endsol-port-entry",
      transformIndexHtml: {
        order: "pre" as const,
        handler: (html: string) => html.replace("/src/main.tsx", "/src/ports/main.tsx"),
      },
    }] : []),
  ],
  build: { outDir: mode === "ports" ? "dist-ports" : "dist" },
}))
