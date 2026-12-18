"use client";

import { memo } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

// 提到模块级：避免每次渲染都新建插件数组与组件映射，memo 才能真正生效。
const REMARK_PLUGINS = [remarkGfm];

const MARKDOWN_COMPONENTS: Components = {
  p: ({ children }) => <p className="mb-3 last:mb-0">{children}</p>,
  ul: ({ children }) => (
    <ul className="mb-3 list-disc space-y-1.5 pl-5 marker:text-ink-faint">
      {children}
    </ul>
  ),
  ol: ({ children }) => (
    <ol className="mb-3 list-decimal space-y-1.5 pl-5 marker:text-ink-faint">
      {children}
    </ol>
  ),
  li: ({ children }) => <li className="leading-[1.47]">{children}</li>,
  h1: ({ children }) => (
    <h2 className="mb-2 mt-5 text-[21px] font-semibold leading-[1.2] tracking-[-0.01em]">
      {children}
    </h2>
  ),
  h2: ({ children }) => (
    <h3 className="mb-2 mt-5 text-[19px] font-semibold leading-[1.25]">{children}</h3>
  ),
  h3: ({ children }) => (
    <h4 className="mb-1.5 mt-4 text-[17px] font-semibold">{children}</h4>
  ),
  a: ({ href, children }) => (
    <a
      href={href}
      target="_blank"
      rel="noreferrer"
      className="text-action underline-offset-2 hover:underline"
    >
      {children}
    </a>
  ),
  blockquote: ({ children }) => (
    <blockquote className="mb-3 rounded-r-[14px] border-l-2 border-hairline bg-parchment/50 py-2 pl-4 pr-3 text-ink-muted">
      {children}
    </blockquote>
  ),
  code: ({ className, children }) => {
    const isBlock = /language-/.test(className ?? "");
    return (
      <code
        className={
          isBlock
            ? "text-[13px]"
            : "rounded-[8px] bg-parchment px-1.5 py-0.5 text-[15px]"
        }
      >
        {children}
      </code>
    );
  },
  pre: ({ children }) => (
    <pre className="mb-4 overflow-x-auto rounded-[16px] border border-hairline/70 bg-parchment p-4 text-[13px] leading-6">
      {children}
    </pre>
  ),
  table: ({ children }) => (
    <div className="mb-4 overflow-x-auto rounded-[16px] border border-hairline">
      <table className="w-full border-collapse text-left text-[14px]">
        {children}
      </table>
    </div>
  ),
  th: ({ children }) => (
    <th className="border-b border-hairline bg-parchment px-3 py-2 text-[13px] font-semibold">
      {children}
    </th>
  ),
  td: ({ children }) => (
    <td className="border-b border-hairline px-3 py-2 text-[14px] last:border-b-0">
      {children}
    </td>
  ),
  hr: () => <hr className="my-5 border-hairline" />,
};

export const Markdown = memo(function Markdown({ children }: { children: string }) {
  return (
    <ReactMarkdown remarkPlugins={REMARK_PLUGINS} components={MARKDOWN_COMPONENTS}>
      {children}
    </ReactMarkdown>
  );
});
