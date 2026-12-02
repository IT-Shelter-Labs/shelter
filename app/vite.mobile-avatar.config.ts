import { defineConfig } from "vite";
import { resolve } from "node:path";

export default defineConfig({
  root: resolve(import.meta.dirname, "mobile-avatar"),
  base: "./",
  publicDir: false,
  build: {
    target: "chrome100",
    assetsInlineLimit: 0,
    emptyOutDir: true,
  },
});
