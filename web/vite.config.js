// Vite 构建配置：Vue 插件 + 开发代理（/api 转发到本地后端）
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  build: {
    rollupOptions: {
      output: {
        // 入口 JS 文件名前缀 index→app：2026-12-09 修复 .js MIME（text/plain→application/javascript）后，
        // 浏览器缓存里同 URL 的旧响应头无法被 304 刷新，换产物文件名以彻底绕开被污染的缓存条目
        entryFileNames: 'assets/app-[hash].js'
      }
    }
  },
  server: {
    proxy: {
      // 开发环境把 /api 请求代理到后端；生产环境由后端直接托管 dist，同源无需 CORS（跨域资源共享）
      // 端口 8010：8000 被本机其他服务占用（2026-12-09 实测）
      '/api': {
        target: 'http://127.0.0.1:8010',
        changeOrigin: true
      }
    }
  }
})
