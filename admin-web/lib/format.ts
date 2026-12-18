const NODE_TYPE_LABELS: Record<string, string> = {
  "chat.turn": "对话请求",
  "agent.step": "Agent 决策",
  "agent.finalize": "最终作答",
  "llm.call": "模型调用",
  "tool.call": "工具调用",
  "retrieval.search": "知识库检索",
  "retrieval.recall": "向量召回",
  "retrieval.rerank": "重排序",
  "memory.recall": "记忆召回",
  "memory.extract": "记忆抽取",
};

/** span 名映射成可读的节点类型，未知名称按规则兜底或原样展示。 */
export function nodeTypeLabel(name: string): string {
  const label = NODE_TYPE_LABELS[name];
  if (label) return label;
  if (name.startsWith("retrieval.")) return `检索: ${name.slice("retrieval.".length)}`;
  if (name.startsWith("memory.")) return `记忆: ${name.slice("memory.".length)}`;
  if (name.startsWith("tool.")) return `工具: ${name.slice("tool.".length)}`;
  if (name.startsWith("llm.")) return `模型: ${name.slice("llm.".length)}`;
  return name || "未知节点";
}

/** 按节点名给树节点分配一个稳定的强调色。 */
export function nodeAccent(name: string): string {
  if (name === "chat.turn") return "#0066cc";
  if (name.startsWith("llm.") || name.startsWith("agent.")) return "#7c3aed";
  if (name.startsWith("tool.")) return "#d97706";
  if (name.startsWith("retrieval.") || name.startsWith("rag.")) return "#0d9488";
  if (name.startsWith("memory.")) return "#db2777";
  return "#6e6e73";
}

function pad(value: number): string {
  return value.toString().padStart(2, "0");
}

/** 格式化为本地时间 YYYY-MM-DD HH:mm:ss.SSS。 */
export function formatDateTime(value?: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return (
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ` +
    `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}.` +
    date.getMilliseconds().toString().padStart(3, "0")
  );
}

/** 请求耗时：毫秒级保留 1 位小数，超过 1 秒换算成秒。 */
export function formatDuration(value?: number | null): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  if (value >= 1000) return `${(value / 1000).toFixed(2)}s`;
  return `${value.toFixed(value >= 100 ? 0 : 1)}ms`;
}

/** 树节点上的 token 展示。 */
export function formatNodeTokens(span: {
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
}): string {
  if (!span.total_tokens) return "— token";
  return `${span.total_tokens.toLocaleString()} token`;
}

export function formatNumber(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return value.toLocaleString();
}

const OUTCOME_LABELS: Record<string, string> = {
  done: "成功",
  error: "失败",
  interrupted: "中断",
};

/** 整轮结果的展示文案。 */
export function outcomeLabel(value?: string | null): string {
  if (!value) return "—";
  return OUTCOME_LABELS[value] ?? value;
}

/** 整轮结果对应的 Tag 颜色。 */
export function outcomeColor(value?: string | null): string {
  if (value === "done") return "success";
  if (value === "error") return "error";
  if (value === "interrupted") return "warning";
  return "default";
}
