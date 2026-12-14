"use client";

import { ChatProvider } from "@/components/chat-context";
import { ChatPanel } from "@/components/chat-panel";
import { SettingsDialog } from "@/components/settings-dialog";
import { Sidebar } from "@/components/sidebar";
import { useChatController } from "@/lib/use-chat";

export default function Home() {
  const chat = useChatController();

  return (
    <ChatProvider value={chat}>
      <div className="flex h-screen overflow-hidden">
        <Sidebar />
        <ChatPanel />
        <SettingsDialog />
      </div>
    </ChatProvider>
  );
}
