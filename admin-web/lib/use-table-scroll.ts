"use client";

import { useEffect, useRef, useState, type DependencyList } from "react";

// 表格内容区最小高度，避免窗口过矮时表格被压没
const MIN_TABLE_HEIGHT = 200;
// 管理台 Content 底部内边距（对应 app-shell.tsx 的 padding: "28px 32px 40px"）
const CONTENT_BOTTOM_PADDING = 40;
// globals.css 中 .table-card .ant-pagination 的上下 margin 之和
const PAGINATION_MARGIN = 28;

/**
 * 根据可视窗口高度动态计算 Table scroll.y，
 * 保证标题、表格（含表头）与分页器能同时显示在一屏内，表格内容区在自身内部滚动。
 */
export function useTableScrollY(deps: DependencyList = []) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [scrollY, setScrollY] = useState(MIN_TABLE_HEIGHT);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const update = () => {
      const cardTop =
        container.getBoundingClientRect().top + window.scrollY;
      const toolbarHeight =
        container.querySelector<HTMLElement>(".table-toolbar")?.offsetHeight ?? 0;
      const theadHeight =
        container.querySelector<HTMLElement>(".ant-table-thead")?.offsetHeight ?? 0;
      const pagination = container.querySelector<HTMLElement>(".ant-table-pagination");
      const paginationHeight = pagination
        ? pagination.offsetHeight + PAGINATION_MARGIN
        : 0;

      const available =
        window.innerHeight -
        cardTop -
        CONTENT_BOTTOM_PADDING -
        toolbarHeight -
        theadHeight -
        paginationHeight;

      setScrollY(Math.max(MIN_TABLE_HEIGHT, Math.floor(available)));
    };

    update();
    const observer = new ResizeObserver(update);
    observer.observe(container);
    window.addEventListener("resize", update);
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", update);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  return { containerRef, scrollY };
}
