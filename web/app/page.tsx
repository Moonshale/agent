"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { useAuth } from "@/components/auth-context";
import { ChatProvider } from "@/components/chat-context";
import { ChatPanel } from "@/components/chat-panel";
import { SettingsDialog } from "@/components/settings-dialog";
import { Sidebar } from "@/components/sidebar";
import { useChatController } from "@/lib/use-chat";

export default function Home() {
  const router = useRouter();
  const { user, ready } = useAuth();

  // 未登录或令牌失效时跳转登录页
  useEffect(() => {
    if (ready && !user) router.replace("/login");
  }, [ready, user, router]);

  if (!ready || !user) {
    return (
      <div className="flex h-screen items-center justify-center text-[14px] text-ink-faint">
        加载中…
      </div>
    );
  }

  return <ChatWorkspace />;
}

function ChatWorkspace() {
  const chat = useChatController();

  return (
    <ChatProvider value={chat}>
      <div className="flex h-screen gap-3 overflow-hidden bg-parchment p-3 pl-0">
        <Sidebar />
        <ChatPanel />
        <SettingsDialog />
      </div>
    </ChatProvider>
  );
}
