"use client";

import { ShieldAlert } from "lucide-react";
import { memo } from "react";

import { Button } from "@/components/ui/button";
import type { ToolCall } from "@/lib/api";

const TOOL_LABELS: Record<string, string> = {
  search_docs: "知识库检索",
  get_weather: "查询天气",
  web_search: "联网搜索",
};

interface ConfirmCardProps {
  calls: ToolCall[];
  busy: boolean;
  onApprove: () => void;
  onReject: () => void;
}

// 人工确认卡片：直接贴在输入框上方，避免弹窗打断阅读。
export const ConfirmCard = memo(function ConfirmCard({
  calls,
  busy,
  onApprove,
  onReject,
}: ConfirmCardProps) {
  return (
    <div className="mb-3 rounded-[22px] border border-hairline bg-canvas p-4 shadow-[0_8px_24px_rgba(0,0,0,0.06)]">
      <div className="flex items-start gap-2.5">
        <ShieldAlert size={16} strokeWidth={1.8} className="mt-0.5 shrink-0 text-action" />
        <div className="min-w-0">
          <p className="text-[14px] font-semibold text-ink">需要你确认后才会执行工具</p>
          <p className="mt-0.5 text-[12px] leading-5 text-ink-muted">
            允许后继续生成；拒绝会跳过这次调用，由模型基于拒绝结果重新作答。
          </p>
        </div>
      </div>

      <ul className="mt-3 space-y-2">
        {calls.map((call) => (
          <li key={call.id} className="rounded-[16px] bg-parchment/80 px-3.5 py-2.5">
            <div className="flex items-baseline justify-between gap-3">
              <span className="text-[13px] font-medium text-ink">
                {TOOL_LABELS[call.name] ?? call.name}
              </span>
              <span className="font-mono text-[11px] text-ink-faint">{call.name}</span>
            </div>
            <pre className="mt-1 max-h-32 overflow-auto rounded-[10px] text-[12px] leading-5 text-ink-muted">
              {JSON.stringify(call.args ?? {}, null, 2)}
            </pre>
          </li>
        ))}
      </ul>

      <div className="mt-3 flex items-center justify-end gap-2">
        <Button variant="secondary" size="sm" onClick={onReject} disabled={busy}>
          拒绝
        </Button>
        <Button size="sm" onClick={onApprove} disabled={busy}>
          允许执行
        </Button>
      </div>
    </div>
  );
});
