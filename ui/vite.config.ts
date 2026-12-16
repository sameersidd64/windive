import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Relative paths: the built page is opened from disk.
export default defineConfig({
  base: "./",
  plugins: [react(), tailwindcss()],
  build: { target: "chrome140", outDir: "dist", assetsInlineLimit: 0 },
});
