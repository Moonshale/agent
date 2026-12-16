"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { ApartmentOutlined, TeamOutlined } from "@ant-design/icons";
import { Layout, Menu } from "antd";

const { Sider, Content } = Layout;

const NAV_ITEMS = [
  { key: "/users", label: "用户管理", icon: <TeamOutlined /> },
  { key: "/traces", label: "Trace 管理", icon: <ApartmentOutlined /> },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();

  const activeKey =
    NAV_ITEMS.find(
      (item) => pathname === item.key || pathname.startsWith(`${item.key}/`),
    )?.key ?? "/traces";

  return (
    <Layout style={{ minHeight: "100vh" }}>
      <Sider
        width={220}
        theme="light"
        style={{
          position: "fixed",
          insetBlock: 0,
          left: 0,
          zIndex: 20,
          borderRight: "1px solid var(--admin-border)",
          display: "flex",
          flexDirection: "column",
        }}
      >
        <Link
          href="/traces"
          className="sider-brand"
          style={{ color: "inherit", textDecoration: "none" }}
        >
          <span className="logo">A</span>
          <span>
            <div className="title">Agent 管理台</div>
            <div className="caption">运维与链路追踪</div>
          </span>
        </Link>

        <div style={{ flex: 1, paddingTop: 10 }}>
          <Menu
            mode="inline"
            selectedKeys={[activeKey]}
            items={NAV_ITEMS}
            onClick={({ key }) => router.push(key)}
            style={{ borderInlineEnd: "none" }}
          />
        </div>

        <div className="sider-footer">管理台 · 本地开发</div>
      </Sider>

      <Layout style={{ marginInlineStart: 220, minHeight: "100vh" }}>
        <Content style={{ padding: "28px 32px 40px" }}>{children}</Content>
      </Layout>
    </Layout>
  );
}
