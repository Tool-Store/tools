import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import { viteSingleFile } from "vite-plugin-singlefile";

export default defineConfig({
  plugins: [react(), viteSingleFile()],
  build: {
    outDir: "../ui_dist",
    emptyOutDir: true,
    // Older targets rewrite light-dark() to follow the device's theme, not the chat app's.
    cssTarget: ["chrome123", "firefox120", "safari17.5"],
  },
});
