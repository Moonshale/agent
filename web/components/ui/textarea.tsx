"use client";

import type * as React from "react";

import { cn } from "@/lib/utils";

/* 基础文本域：边框、圆角与 focus 环由外层容器负责，这里只管排版。 */
function Textarea({ className, ...props }: React.ComponentProps<"textarea">) {
  return (
    <textarea
      data-slot="textarea"
      className={cn(
        "w-full resize-none bg-transparent text-[17px] leading-[1.47] text-ink placeholder:text-ink-faint focus:outline-none",
        className,
      )}
      {...props}
    />
  );
}

export { Textarea };
