import type { NextConfig } from "next";

// 浏览器统一请求同源 /api/v1，由 Next 代理到后端，避免跨域（含预检）问题
const backendOrigin = process.env.BACKEND_ORIGIN ?? "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  // 允许通过 127.0.0.1 访问 dev server，避免 Next 提示 Cross origin request
  allowedDevOrigins: ["127.0.0.1", "localhost"],
  async rewrites() {
    return [
      {
        source: "/api/v1/:path*",
        destination: `${backendOrigin}/api/v1/:path*`,
      },
    ];
  },
};

export default nextConfig;
