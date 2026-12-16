"use client";

import "@ant-design/v5-patch-for-react-19";

import { AntdRegistry } from "@ant-design/nextjs-registry";
import { App, ConfigProvider, type ThemeConfig } from "antd";
import zhCN from "antd/locale/zh_CN";

const theme: ThemeConfig = {
  token: {
    colorPrimary: "#0066cc",
    colorInfo: "#0066cc",
    colorLink: "#0066cc",
    colorSuccess: "#16a34a",
    colorWarning: "#d97706",
    colorError: "#dc2626",
    colorText: "#1d1d1f",
    colorTextSecondary: "#6e6e73",
    colorTextTertiary: "#86868b",
    colorBgLayout: "#f5f5f7",
    colorBorder: "#d2d2d7",
    colorBorderSecondary: "#e5e5ea",
    borderRadius: 10,
    borderRadiusLG: 14,
    controlHeight: 36,
    fontSize: 14,
    fontFamily:
      '-apple-system, BlinkMacSystemFont, "SF Pro Display", "SF Pro Text", "Segoe UI Variable Display", "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif',
  },
  components: {
    Layout: {
      siderBg: "#ffffff",
      bodyBg: "#f5f5f7",
    },
    Menu: {
      itemBorderRadius: 8,
      itemHeight: 42,
      itemMarginInline: 10,
      itemSelectedBg: "#eaf3fc",
      itemSelectedColor: "#0066cc",
      itemHoverBg: "#f5f5f7",
      activeBarBorderWidth: 0,
      iconSize: 16,
    },
    Table: {
      headerBg: "#f5f5f7",
      headerColor: "#6e6e73",
      headerSplitColor: "transparent",
      borderColor: "#ececf0",
      rowHoverBg: "#fafafc",
      cellPaddingBlock: 14,
      cellPaddingInline: 16,
      fontSize: 13,
    },
    Card: {
      borderRadiusLG: 14,
      colorBorderSecondary: "#e5e5ea",
    },
    Button: {
      fontWeight: 500,
      primaryShadow: "0 4px 10px rgba(0, 102, 204, 0.22)",
    },
    Input: {
      activeShadow: "0 0 0 2px rgba(0, 113, 227, 0.16)",
    },
    Drawer: {
      paddingLG: 20,
    },
    Tree: {
      directoryNodeSelectedBg: "#eaf3fc",
      nodeHoverBg: "#f5f5f7",
    },
    Descriptions: {
      itemPaddingBottom: 8,
    },
  },
};

export function Providers({ children }: { children: React.ReactNode }) {
  return (
    <AntdRegistry>
      <ConfigProvider locale={zhCN} theme={theme}>
        <App>{children}</App>
      </ConfigProvider>
    </AntdRegistry>
  );
}
