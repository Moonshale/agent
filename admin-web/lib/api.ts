// 默认同源走 Next rewrites 代理；需要直连后端时再设置 NEXT_PUBLIC_API_BASE
export const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "";

export interface Paginated<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface AdminUser {
  id: string;
  username: string;
  phone: string | null;
  is_active: boolean;
  created_at: string;
}

export interface TraceRecord {
  trace_id: string;
  query: string;
  answer: string;
  info_type: string;
  request_time: string;
  user_id: string | null;
  outcome: string | null;
  duration_ms: number | null;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  models: string[];
  tools: string[];
  retry_count: number;
  error_summary: string | null;
}

export interface TraceSpan {
  span_id: string;
  parent_span_id: string | null;
  name: string;
  kind: string;
  start_time: string;
  end_time: string;
  duration_ms: number;
  attributes: Record<string, unknown>;
  input: string;
  output: string;
  raw_output: string;
  status_code: string;
  status_message: string | null;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
}

export interface TraceDetail extends TraceRecord {
  spans: TraceSpan[];
}

function buildQuery(params: Record<string, string | number | undefined | null>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") {
      search.set(key, String(value));
    }
  }
  const query = search.toString();
  return query ? `?${query}` : "";
}

async function request<T>(path: string): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: { Accept: "application/json" },
    cache: "no-store",
  });
  if (!response.ok) {
    let message = `请求失败（HTTP ${response.status}）`;
    try {
      const body = (await response.json()) as { detail?: string };
      if (body.detail) message = body.detail;
    } catch {
      // 响应不是 JSON，保留默认错误信息
    }
    throw new Error(message);
  }
  return (await response.json()) as T;
}

export function listUsers(params: {
  page: number;
  pageSize: number;
  keyword?: string;
}): Promise<Paginated<AdminUser>> {
  return request(
    `/api/v1/admin/users${buildQuery({
      page: params.page,
      page_size: params.pageSize,
      keyword: params.keyword?.trim() || undefined,
    })}`,
  );
}

export function listTraces(params: {
  page: number;
  pageSize: number;
  keyword?: string;
}): Promise<Paginated<TraceRecord>> {
  return request(
    `/api/v1/admin/traces${buildQuery({
      page: params.page,
      page_size: params.pageSize,
      keyword: params.keyword?.trim() || undefined,
    })}`,
  );
}

export function getTraceDetail(traceId: string): Promise<TraceDetail> {
  return request(`/api/v1/admin/traces/${encodeURIComponent(traceId)}`);
}
