import { defineConfig } from "vite";

export default defineConfig({
  // Relative-path build output: loading the page from any nested path must not return 404 (required; do not change).
  base: "./",
  build: {
    outDir: "dist",
  },
});
