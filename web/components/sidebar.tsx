"use client";

import { Check, LogOut, Pencil, Plus, Settings, Trash2, X } from "lucide-react";
import { memo, useEffect, useRef, useState } from "react";

import { useAuth } from "@/components/auth-context";
import { useChat } from "@/components/chat-context";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type { Conversation } from "@/lib/api";

export function Sidebar() {
  const { state, actions, meta } = useChat();
  const { user, logout } = useAuth();

  return (
    <aside className="flex h-full w-[272px] shrink-0 flex-col border-r border-hairline bg-parchment">
      <div className="flex items-center justify-between px-5 pb-2 pt-5">
        <span className="text-[14px] font-semibold text-ink">会话</span>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          onClick={actions.create}
          disabled={meta.creating}
          title="新建会话"
          aria-label="新建会话"
        >
          <Plus size={17} strokeWidth={1.8} />
        </Button>
      </div>

      <nav className="flex-1 overflow-y-auto px-3 pb-3 pt-1">
        {state.conversations.length === 0 ? (
          <p className="px-2 py-4 text-[13px] leading-6 text-ink-faint">
            还没有会话，点右上角 + 新建
          </p>
        ) : (
          <ul className="space-y-0.5">
            {state.conversations.map((conversation) => (
              <ConversationItem
                key={conversation.id}
                conversation={conversation}
                active={conversation.id === state.activeId}
                onSelect={actions.select}
                onRename={actions.rename}
                onDelete={actions.remove}
              />
            ))}
          </ul>
        )}
      </nav>

      <div className="border-t border-hairline px-3 py-3">
        <div className="flex items-center justify-between gap-2 px-2 pb-2">
          <span
            className="min-w-0 flex-1 truncate text-[13px] text-ink-muted"
            title={user?.username}
          >
            {user?.username}
          </span>
          <Button
            type="button"
            variant="ghost"
            size="icon-xs"
            onClick={logout}
            title="退出登录"
            aria-label="退出登录"
            className="text-ink-faint hover:bg-canvas"
          >
            <LogOut size={14} strokeWidth={1.8} />
          </Button>
        </div>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={actions.openSettings}
          className="h-9 w-full justify-start gap-2.5 rounded-[8px] px-2 text-[14px]"
        >
          <Settings size={16} strokeWidth={1.6} />
          设置
        </Button>
      </div>
    </aside>
  );
}

interface ConversationItemProps {
  conversation: Conversation;
  active: boolean;
  onSelect: (id: number) => void;
  onRename: (id: number, title: string) => void;
  onDelete: (id: number) => void;
}

// 只接收稳定回调与自身数据，列表滚动/流式输出时不会整体重渲染。
const ConversationItem = memo(function ConversationItem({
  conversation,
  active,
  onSelect,
  onRename,
  onDelete,
}: ConversationItemProps) {
  const [editing, setEditing] = useState(false);

  if (editing) {
    return (
      <li>
        <RenameForm
          initial={conversation.title}
          onCommit={(title) => {
            onRename(conversation.id, title);
            setEditing(false);
          }}
          onCancel={() => setEditing(false)}
        />
      </li>
    );
  }

  return (
    <li>
      <div
        role="button"
        tabIndex={0}
        onClick={() => onSelect(conversation.id)}
        onKeyDown={(event) => {
          if (event.key === "Enter") onSelect(conversation.id);
        }}
        className={`group flex h-9 cursor-pointer items-center gap-1 rounded-[8px] px-2.5 text-[14px] ${
          active
            ? "bg-canvas text-ink ring-1 ring-black/5"
            : "text-ink-muted hover:bg-canvas/70 hover:text-ink"
        }`}
      >
        <span className="min-w-0 flex-1 truncate">{conversation.title}</span>
        <span className="flex items-center gap-0.5 opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100">
          <Button
            type="button"
            variant="ghost"
            size="icon-xs"
            aria-label="重命名会话"
            onClick={(event) => {
              event.stopPropagation();
              setEditing(true);
            }}
            className="text-ink-faint hover:bg-parchment"
          >
            <Pencil size={13} strokeWidth={1.8} />
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="icon-xs"
            aria-label="删除会话"
            onClick={(event) => {
              event.stopPropagation();
              if (window.confirm(`删除「${conversation.title}」？此操作不可恢复。`)) {
                onDelete(conversation.id);
              }
            }}
            className="text-ink-faint hover:bg-parchment hover:text-[#c8102e]"
          >
            <Trash2 size={13} strokeWidth={1.8} />
          </Button>
        </span>
      </div>
    </li>
  );
});

interface RenameFormProps {
  initial: string;
  onCommit: (title: string) => void;
  onCancel: () => void;
}

// 重命名的显式变体：独立组件，用挂载/卸载代替编辑态分支里的状态重置。
function RenameForm({ initial, onCommit, onCancel }: RenameFormProps) {
  const [value, setValue] = useState(initial);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    inputRef.current?.focus();
    inputRef.current?.select();
  }, []);

  const commit = () => {
    const title = value.trim();
    if (title && title !== initial) onCommit(title);
    else onCancel();
  };

  return (
    <div className="flex h-9 items-center gap-1 rounded-[8px] bg-canvas px-2 ring-2 ring-action-focus">
      <Input
        ref={inputRef}
        value={value}
        onChange={(event) => setValue(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter") commit();
          if (event.key === "Escape") onCancel();
        }}
        className="h-auto min-w-0 flex-1 border-0 bg-transparent px-0 text-[14px] focus:ring-0"
      />
      <Button
        type="button"
        variant="ghost"
        size="icon-xs"
        onClick={commit}
        aria-label="保存名称"
        className="hover:bg-parchment"
      >
        <Check size={14} strokeWidth={1.8} />
      </Button>
      <Button
        type="button"
        variant="ghost"
        size="icon-xs"
        onClick={onCancel}
        aria-label="取消重命名"
        className="hover:bg-parchment"
      >
        <X size={14} strokeWidth={1.8} />
      </Button>
    </div>
  );
}
