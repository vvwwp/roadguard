import { defineConfig } from "vite";

export default defineConfig({
  server: {
    port: 5173,
    proxy: {
      "/api": process.env.ROADGUARD_API_PROXY ?? "http://localhost:8000",
      "/health": process.env.ROADGUARD_API_PROXY ?? "http://localhost:8000",
      "/docs": process.env.ROADGUARD_API_PROXY ?? "http://localhost:8000",
      "/openapi.json": process.env.ROADGUARD_API_PROXY ?? "http://localhost:8000"
    }
  }
});
