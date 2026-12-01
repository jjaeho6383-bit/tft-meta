import { defineConfig } from "vite";

// GitHub Pages(하위 경로)에서도 동작하도록 상대 경로 빌드
export default defineConfig({
  base: "./",
  server: { port: 5173, strictPort: true },
});
