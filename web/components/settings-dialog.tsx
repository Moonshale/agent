"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { X } from "lucide-react";
import { useEffect, useState } from "react";

import { useChat } from "@/components/chat-context";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { api, type AppSettings, type MemoryMode, type Transport } from "@/lib/api";
import { cn } from "@/lib/utils";

const MEMORY_MODES: { value: MemoryMode; label: string; description: string }[] = [
  {
    value: "window",
    label: "滑动窗口",
    description: "只保留最近 N 条消息，更早的直接丢弃。",
  },
  {
    value: "token",
    label: "Token 截断",
    description: "从最新消息往前累加，超出 token 预算的历史被丢弃。",
  },
  {
    value: "summary",
    label: "摘要模式",
    description: "把全部历史压缩成一段摘要，不再携带原始消息。",
  },
  {
    value: "summary_buffer",
    label: "摘要 + 窗口",
    description: "最近 N 条保留原文，更早的消息压缩成摘要。",
  },
];

const TRANSPORT_OPTIONS: { value: Transport; label: string; description: string }[] = [
  { value: "post", label: "POST", description: "POST 请求 + fetch 读取流式响应。" },
  { value: "get", label: "GET", description: "GET 请求 + EventSource 读取流式响应。" },
  { value: "ws", label: "WebSocket", description: "长连接推送，适合连续多轮对话。" },
];

export function SettingsDialog() {
  const { state, actions, meta } = useChat();
  const open = meta.settingsOpen;
  const onClose = actions.closeSettings;
  const transport = state.transport;
  const onTransportChange = actions.setTransport;

  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<AppSettings | null>(null);

  const settingsQuery = useQuery({
    queryKey: ["settings"],
    queryFn: api.getSettings,
    enabled: open,
  });

  useEffect(() => {
    if (settingsQuery.data) setDraft(settingsQuery.data);
  }, [settingsQuery.data]);

  const saveMutation = useMutation({
    mutationFn: api.updateSettings,
    onSuccess: (settings) => {
      queryClient.setQueryData(["settings"], settings);
      onClose();
    },
  });

  const update = <K extends keyof AppSettings>(key: K, value: AppSettings[K]) => {
    setDraft((prev) => (prev ? { ...prev, [key]: value } : prev));
  };

  const usesWindow = draft?.memory_mode === "window" || draft?.memory_mode === "summary_buffer";
  const usesTokens = draft?.memory_mode === "token";

  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      {/* 关闭时直接卸载内容，下次打开重新同步草稿 */}
      {open ? (
        <DialogContent
          aria-describedby={undefined}
          className="flex max-h-[82vh] flex-col overflow-hidden"
        >
          <DialogHeader>
            <DialogTitle>设置</DialogTitle>
            <DialogClose asChild>
              <Button
                variant="ghost"
                size="icon"
                aria-label="关闭设置"
                className="text-ink-faint hover:bg-parchment"
              >
                <X size={16} strokeWidth={1.8} />
              </Button>
            </DialogClose>
          </DialogHeader>

          <div className="flex-1 overflow-y-auto px-6 py-5">
            <section>
              <h3 className="text-[14px] font-semibold text-ink">会话记忆</h3>
              <p className="mt-1 text-[12px] leading-5 text-ink-faint">
                决定每次提问时带多少历史消息给模型，修改后对新提问立即生效。
              </p>

              <div className="mt-3 space-y-2">
                {MEMORY_MODES.map((mode) => (
                  <OptionCard
                    key={mode.value}
                    label={mode.label}
                    description={mode.description}
                    active={draft?.memory_mode === mode.value}
                    disabled={!draft}
                    onSelect={() => update("memory_mode", mode.value)}
                  />
                ))}
              </div>

              <div className="mt-4 grid grid-cols-2 gap-3">
                <label className="block">
                  <span className="text-[12px] text-ink-muted">保留最近消息条数</span>
                  <Input
                    type="number"
                    min={1}
                    max={50}
                    disabled={!draft || !usesWindow}
                    value={draft?.memory_window_messages ?? ""}
                    onChange={(event) =>
                      update("memory_window_messages", Number(event.target.value) || 1)
                    }
                    className="mt-1.5"
                  />
                </label>
                <label className="block">
                  <span className="text-[12px] text-ink-muted">Token 预算</span>
                  <Input
                    type="number"
                    min={200}
                    max={32000}
                    step={100}
                    disabled={!draft || !usesTokens}
                    value={draft?.memory_max_tokens ?? ""}
                    onChange={(event) =>
                      update("memory_max_tokens", Number(event.target.value) || 200)
                    }
                    className="mt-1.5"
                  />
                </label>
              </div>
            </section>

            <section className="mt-6 border-t border-hairline pt-5">
              <h3 className="text-[14px] font-semibold text-ink">请求方式</h3>
              <p className="mt-1 text-[12px] leading-5 text-ink-faint">
                选择与后端通信的方式，修改后立即生效，保存在当前浏览器。
              </p>

              <div className="mt-3 space-y-2">
                {TRANSPORT_OPTIONS.map((option) => (
                  <OptionCard
                    key={option.value}
                    label={option.label}
                    description={option.description}
                    active={transport === option.value}
                    onSelect={() => onTransportChange(option.value)}
                  />
                ))}
              </div>
            </section>
          </div>

          <DialogFooter>
            <span className="text-[12px] text-[#c8102e]">
              {saveMutation.isError
                ? saveMutation.error instanceof Error
                  ? saveMutation.error.message
                  : "保存失败"
                : settingsQuery.isError
                  ? "读取设置失败"
                  : ""}
            </span>
            <div className="flex items-center gap-3">
              <Button variant="plain" size="sm" className="h-auto px-0 text-[14px]" onClick={onClose}>
                取消
              </Button>
              <Button
                disabled={!draft || saveMutation.isPending}
                onClick={() => draft && saveMutation.mutate(draft)}
              >
                {saveMutation.isPending ? "保存中…" : "保存"}
              </Button>
            </div>
          </DialogFooter>
        </DialogContent>
      ) : null}
    </Dialog>
  );
}

interface OptionCardProps {
  label: string;
  description: string;
  active: boolean;
  disabled?: boolean;
  onSelect: () => void;
}

/* 单选卡片：外观由 active 决定，用 Button 承载语义与按下反馈。 */
function OptionCard({ label, description, active, disabled, onSelect }: OptionCardProps) {
  return (
    <Button
      type="button"
      variant="secondary"
      disabled={disabled}
      onClick={onSelect}
      aria-pressed={active}
      className={cn(
        "h-auto w-full items-start justify-start gap-3 rounded-[12px] px-3.5 py-2.5 text-left whitespace-normal",
        active && "border-action bg-action-soft hover:bg-action-soft",
      )}
    >
      <span
        className={cn(
          "mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full border",
          active ? "border-action" : "border-hairline",
        )}
      >
        {active ? <span className="h-2 w-2 rounded-full bg-action" /> : null}
      </span>
      <span className="min-w-0">
        <span className="block text-[14px] font-medium text-ink">{label}</span>
        <span className="mt-0.5 block text-[12px] leading-5 font-normal text-ink-muted">
          {description}
        </span>
      </span>
    </Button>
  );
}
