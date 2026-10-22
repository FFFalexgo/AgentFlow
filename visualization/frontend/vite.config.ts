import { fileURLToPath } from "node:url"

import tailwindcss from "@tailwindcss/vite"
import react from "@vitejs/plugin-react"
import { defineConfig } from "vite"

// https://vite.dev/config/
export default defineConfig(({ mode }) => ({
  root:
    mode === "demo"
      ? fileURLToPath(new URL("./demo", import.meta.url))
      : undefined,
  base: mode === "demo" ? "./" : "/",
  publicDir: mode === "demo" ? false : "public",
  build:
    mode === "demo" ? { outDir: "../dist-demo", emptyOutDir: true } : undefined,
  plugins: [react(), tailwindcss()],
  server: {
    proxy: {
      "/api": "http://127.0.0.1:8766",
    },
  },
  resolve: {
    alias: {
      "@": fileURLToPath(new URL("./src", import.meta.url)),
    },
  },
}))
