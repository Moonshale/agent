"use client";

import type * as React from "react";

import { cn } from "@/lib/utils";

function Input({ className, type, ...props }: React.ComponentProps<"input">) {
  return (
    <input
      type={type}
      data-slot="input"
      className={cn(
        "h-11 w-full rounded-[12px] border border-hairline bg-canvas px-3.5 text-[15px] text-ink",
        "placeholder:text-ink-faint focus:border-action-focus focus:ring-2 focus:ring-action-focus/20 focus:outline-none",
        "disabled:bg-parchment disabled:text-ink-faint",
        className,
      )}
      {...props}
    />
  );
}

export { Input };
