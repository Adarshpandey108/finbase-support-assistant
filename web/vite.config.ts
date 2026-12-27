import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// In development the page runs on port 5180 and passes API calls on to FastAPI on port 8000.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5180,
    proxy: { "/api": "http://127.0.0.1:8000", "/pdfs": "http://127.0.0.1:8000", "/docs": "http://127.0.0.1:8000" },
    fs: { allow: [".."] },
  },
});
