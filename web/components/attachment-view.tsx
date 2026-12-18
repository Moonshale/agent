"use client";

import { FileText, Loader2, X } from "lucide-react";
import { useEffect, useState } from "react";

import { getAttachmentUrl, openAttachment, type AttachmentMeta } from "@/lib/api";

/** 按附件 id 取带登录态的 blob URL，组件卸载后不再更新。 */
export function useAttachmentUrl(id: number) {
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setFailed(false);
    getAttachmentUrl(id)
      .then((value) => {
        if (!cancelled) setUrl(value);
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      });
    return () => {
      cancelled = true;
    };
  }, [id]);

  return { url, failed };
}

export function formatFileSize(size: number): string {
  if (size >= 1024 * 1024) return `${(size / 1024 / 1024).toFixed(1)} MB`;
  if (size >= 1024) return `${Math.round(size / 1024)} KB`;
  return `${size} B`;
}

interface AttachmentGalleryProps {
  attachments: AttachmentMeta[];
  /** 传入后在每项右上角显示移除按钮（用于输入框待发送附件）。 */
  onRemove?: (id: number) => void;
  className?: string;
}

/** 消息气泡与输入框共用的附件展示：图片缩略图 + 文件卡片。 */
export function AttachmentGallery({
  attachments,
  onRemove,
  className = "",
}: AttachmentGalleryProps) {
  if (attachments.length === 0) return null;
  return (
    <div className={`flex flex-wrap items-end justify-end gap-2 ${className}`}>
      {attachments.map((attachment) => (
        <AttachmentItem
          key={attachment.id}
          attachment={attachment}
          onRemove={onRemove ? () => onRemove(attachment.id) : undefined}
        />
      ))}
    </div>
  );
}

function AttachmentItem({
  attachment,
  onRemove,
}: {
  attachment: AttachmentMeta;
  onRemove?: () => void;
}) {
  if (attachment.kind === "image") {
    return (
      <ImageThumb
        id={attachment.id}
        filename={attachment.filename}
        onRemove={onRemove}
      />
    );
  }

  return (
    <div className="group/attachment relative flex max-w-[260px] items-center gap-2.5 rounded-[18px] border border-hairline bg-parchment/60 px-3 py-2">
      <button
        type="button"
        onClick={() => void openAttachment(attachment.id)}
        title={`查看 / 下载 ${attachment.filename}`}
        className="flex min-w-0 items-center gap-2.5 text-left"
      >
        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-[12px] bg-canvas text-ink-muted">
          <FileText size={16} strokeWidth={1.8} />
        </span>
        <span className="min-w-0">
          <span className="block truncate text-[13px] font-medium text-ink">
            {attachment.filename}
          </span>
          <span className="block text-[11px] text-ink-faint">
            {formatFileSize(attachment.size)}
            {attachment.page_count ? ` · ${attachment.page_count} 页` : ""}
            {attachment.has_page_images ? " · 扫描版" : ""}
          </span>
        </span>
      </button>
      {onRemove ? <RemoveButton onClick={onRemove} /> : null}
    </div>
  );
}

function ImageThumb({
  id,
  filename,
  onRemove,
}: {
  id: number;
  filename: string;
  onRemove?: () => void;
}) {
  const { url, failed } = useAttachmentUrl(id);

  return (
    <div className="group/attachment relative">
      <button
        type="button"
        onClick={() => void openAttachment(id)}
        title={filename}
        className="block h-[88px] w-[88px] overflow-hidden rounded-[18px] border border-hairline bg-parchment"
      >
        {url ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={url}
            alt={filename}
            className="h-full w-full object-cover"
            loading="lazy"
          />
        ) : (
          <span className="flex h-full w-full items-center justify-center text-ink-faint">
            {failed ? (
              <span className="px-1 text-center text-[10px] leading-4">图片加载失败</span>
            ) : (
              <Loader2 size={16} className="animate-spin" />
            )}
          </span>
        )}
      </button>
      {onRemove ? <RemoveButton onClick={onRemove} /> : null}
    </div>
  );
}

function RemoveButton({ onClick }: { onClick: () => void }) {
  return (
    <button
      type="button"
      aria-label="移除附件"
      title="移除附件"
      onClick={(event) => {
        event.stopPropagation();
        onClick();
      }}
      className="absolute -right-1.5 -top-1.5 flex h-5 w-5 items-center justify-center rounded-full border border-hairline bg-canvas text-ink-muted shadow-sm transition-colors hover:bg-parchment hover:text-ink"
    >
      <X size={11} strokeWidth={2.2} />
    </button>
  );
}
