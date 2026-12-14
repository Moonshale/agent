"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { X } from "lucide-react";
import { useEffect, useState } from "react";

import { useChat } from "@/components/chat-context";
import { api, type AppSettings, type MemoryMode, type Transport } from "@/lib/api";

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

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  const saveMutation = useMutation({
    mutationFn: api.updateSettings,
    onSuccess: (settings) => {
      queryClient.setQueryData(["settings"], settings);
      onClose();
    },
  });

  if (!open) return null;

  const update = <K extends keyof AppSettings>(key: K, value: AppSettings[K]) => {
    setDraft((prev) => (prev ? { ...prev, [key]: value } : prev));
  };

  const usesWindow = draft?.memory_mode === "window" || draft?.memory_mode === "summary_buffer";
  const usesTokens = draft?.memory_mode === "token";

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-[#1d1d1f]/20 p-4 backdrop-blur-[20px] backdrop-saturate-150"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="flex max-h-[82vh] w-full max-w-[560px] flex-col overflow-hidden rounded-[18px] bg-canvas ring-1 ring-black/10">
        <header className="flex items-center justify-between border-b border-hairline px-6 py-4">
          <h2 className="text-[17px] font-semibold text-ink">设置</h2>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭设置"
            className="flex h-8 w-8 items-center justify-center rounded-full text-ink-faint hover:bg-parchment hover:text-ink"
          >
            <X size={16} strokeWidth={1.8} />
          </button>
        </header>

        <div className="flex-1 overflow-y-auto px-6 py-5">
          <section>
            <h3 className="text-[14px] font-semibold text-ink">会话记忆</h3>
            <p className="mt-1 text-[12px] leading-5 text-ink-faint">
              决定每次提问时带多少历史消息给模型，修改后对新提问立即生效。
            </p>

            <div className="mt-3 space-y-2">
              {MEMORY_MODES.map((mode) => {
                const active = draft?.memory_mode === mode.value;
                return (
                  <button
                    key={mode.value}
                    type="button"
                    disabled={!draft}
                    onClick={() => update("memory_mode", mode.value)}
                    aria-pressed={active}
                    className={`flex w-full items-start gap-3 rounded-[12px] border px-3.5 py-2.5 text-left ${
                      active
                        ? "border-action bg-action-soft"
                        : "border-hairline hover:bg-parchment"
                    }`}
                  >
                    <span
                      className={`mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full border ${
                        active ? "border-action" : "border-hairline"
                      }`}
                    >
                      {active ? <span className="h-2 w-2 rounded-full bg-action" /> : null}
                    </span>
                    <span className="min-w-0">
                      <span className="block text-[14px] font-medium text-ink">
                        {mode.label}
                      </span>
                      <span className="mt-0.5 block text-[12px] leading-5 text-ink-muted">
                        {mode.description}
                      </span>
                    </span>
                  </button>
                );
              })}
            </div>

            <div className="mt-4 grid grid-cols-2 gap-3">
              <label className="block">
                <span className="text-[12px] text-ink-muted">保留最近消息条数</span>
                <input
                  type="number"
                  min={1}
                  max={50}
                  disabled={!draft || !usesWindow}
                  value={draft?.memory_window_messages ?? ""}
                  onChange={(event) =>
                    update("memory_window_messages", Number(event.target.value) || 1)
                  }
                  className="mt-1.5 h-11 w-full rounded-[8px] border border-hairline bg-canvas px-3 text-[15px] text-ink outline-none focus:border-action-focus focus:ring-2 focus:ring-action-focus/20 disabled:bg-parchment disabled:text-ink-faint"
                />
              </label>
              <label className="block">
                <span className="text-[12px] text-ink-muted">Token 预算</span>
                <input
                  type="number"
                  min={200}
                  max={32000}
                  step={100}
                  disabled={!draft || !usesTokens}
                  value={draft?.memory_max_tokens ?? ""}
                  onChange={(event) =>
                    update("memory_max_tokens", Number(event.target.value) || 200)
                  }
                  className="mt-1.5 h-11 w-full rounded-[8px] border border-hairline bg-canvas px-3 text-[15px] text-ink outline-none focus:border-action-focus focus:ring-2 focus:ring-action-focus/20 disabled:bg-parchment disabled:text-ink-faint"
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
              {TRANSPORT_OPTIONS.map((option) => {
                const active = transport === option.value;
                return (
                  <button
                    key={option.value}
                    type="button"
                    onClick={() => onTransportChange(option.value)}
                    aria-pressed={active}
                    className={`flex w-full items-start gap-3 rounded-[12px] border px-3.5 py-2.5 text-left ${
                      active
                        ? "border-action bg-action-soft"
                        : "border-hairline hover:bg-parchment"
                    }`}
                  >
                    <span
                      className={`mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full border ${
                        active ? "border-action" : "border-hairline"
                      }`}
                    >
                      {active ? <span className="h-2 w-2 rounded-full bg-action" /> : null}
                    </span>
                    <span className="min-w-0">
                      <span className="block text-[14px] font-medium text-ink">
                        {option.label}
                      </span>
                      <span className="mt-0.5 block text-[12px] leading-5 text-ink-muted">
                        {option.description}
                      </span>
                    </span>
                  </button>
                );
              })}
            </div>
          </section>
        </div>

        <footer className="flex items-center justify-between gap-3 border-t border-hairline px-6 py-3.5">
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
            <button
              type="button"
              onClick={onClose}
              className="text-[14px] text-action hover:underline"
            >
              取消
            </button>
            <button
              type="button"
              disabled={!draft || saveMutation.isPending}
              onClick={() => draft && saveMutation.mutate(draft)}
              className="h-11 rounded-full bg-action px-6 text-[15px] font-medium text-white hover:bg-action-focus disabled:cursor-not-allowed disabled:opacity-40"
            >
              {saveMutation.isPending ? "保存中…" : "保存"}
            </button>
          </div>
        </footer>
      </div>
    </div>
  );
}
