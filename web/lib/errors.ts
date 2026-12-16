/** 面向用户的统一错误提示：不把浏览器 fetch 原始报错或后端内部异常直接透给用户。 */
export const NETWORK_ERROR_MESSAGE = "网络连接异常，请检查网络或稍后重试";
export const SERVICE_ERROR_MESSAGE = "服务暂时不可用，请稍后重试";

const NETWORK_ERROR_PATTERN =
  /failed to fetch|load failed|network|fetch failed|econnrefused|connection (refused|reset)|socket hang up|websocket/i;

const CJK_PATTERN = /[\u4e00-\u9fff]/;

/** 判断是否网络层错误（后端不可达、跨域被拦截、连接中断等）。 */
export function isNetworkError(message: string): boolean {
  return NETWORK_ERROR_PATTERN.test(message);
}

/** 把任意异常转成可展示的提示文案：网络错误给通俗提示，其余无法识别的原始错误统一兜底。 */
export function friendlyErrorMessage(
  error: unknown,
  fallback = SERVICE_ERROR_MESSAGE,
): string {
  const raw =
    typeof error === "string" ? error : error instanceof Error ? error.message : "";
  if (!raw) return fallback;
  if (isNetworkError(raw)) return NETWORK_ERROR_MESSAGE;
  // 后端已整理的面向用户的简短中文提示直接展示
  if (CJK_PATTERN.test(raw) && raw.length <= 60) return raw;
  return fallback;
}

/** HTTP 错误响应转提示：5xx 不暴露内部信息，4xx 仅保留业务中文提示。 */
export function friendlyHttpError(status: number, detail: unknown): string {
  if (status >= 500) return SERVICE_ERROR_MESSAGE;
  if (typeof detail === "string") {
    const message = friendlyErrorMessage(detail, "");
    if (message) return message;
  }
  if (status === 401) return "登录状态已失效，请重新登录";
  if (status === 403) return "没有权限执行该操作";
  if (status === 404) return "请求的内容不存在或已被删除";
  if (status === 429) return "操作过于频繁，请稍后再试";
  return "请求失败，请稍后重试";
}

/** fetch 失败时统一转换成友好错误；主动取消（AbortError）原样抛出。 */
export function toRequestError(error: unknown): Error {
  if (error instanceof Error && error.name === "AbortError") return error;
  return new Error(friendlyErrorMessage(error, NETWORK_ERROR_MESSAGE));
}
