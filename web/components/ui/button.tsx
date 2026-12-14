"use client";

import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import type * as React from "react";

import { cn } from "@/lib/utils";

/*
 * 变体即语义，不做布尔分叉：需要另一种外观就加一个 variant。
 * 所有尺寸/圆角都对齐 Apple 规范（胶囊按钮、18px 卡片、发丝线边框）。
 */
const buttonVariants = cva(
  "inline-flex shrink-0 items-center justify-center gap-2 whitespace-nowrap font-medium transition-colors outline-none select-none focus-visible:outline-2 focus-visible:outline-offset-3 focus-visible:outline-action-focus disabled:cursor-not-allowed disabled:opacity-40 [&_svg]:pointer-events-none [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        primary: "bg-action text-white hover:bg-action-focus",
        secondary: "border border-hairline bg-canvas text-ink hover:bg-parchment",
        ghost: "text-ink-muted hover:bg-canvas hover:text-ink",
        plain: "text-action hover:underline",
      },
      size: {
        default: "h-11 rounded-full px-6 text-[15px]",
        sm: "h-9 rounded-[8px] px-3 text-[14px]",
        icon: "h-8 w-8 rounded-full",
        "icon-xs": "h-6 w-6 rounded-full",
        "icon-lg": "h-9 w-9 rounded-full",
      },
    },
    defaultVariants: {
      variant: "primary",
      size: "default",
    },
  },
);

type ButtonProps = React.ComponentProps<"button"> &
  VariantProps<typeof buttonVariants> & {
    /** 把样式套到子元素上（例如包一层 Link），不额外渲染 <button>。 */
    asChild?: boolean;
  };

function Button({ className, variant, size, asChild = false, ...props }: ButtonProps) {
  const Comp = asChild ? Slot : "button";

  return (
    <Comp
      data-slot="button"
      className={cn(buttonVariants({ variant, size }), className)}
      {...props}
    />
  );
}

export { Button, buttonVariants };
