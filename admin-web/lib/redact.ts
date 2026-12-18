/** 管理台展示用脱敏：默认遮蔽手机号、邮箱、证件号、银行卡与常见令牌。 */

interface RedactRule {
  pattern: RegExp;
  replace: (match: string) => string;
}

const RULES: RedactRule[] = [
  {
    pattern: /data:image\/[a-zA-Z0-9.+-]+;base64,[A-Za-z0-9+/=]{20,}/g,
    replace: () => "[图片 base64 已脱敏]",
  },
  {
    pattern: /Bearer\s+[A-Za-z0-9._-]{12,}/g,
    replace: () => "Bearer [令牌已脱敏]",
  },
  {
    pattern: /\bsk-[A-Za-z0-9_-]{8,}\b/g,
    replace: () => "[密钥已脱敏]",
  },
  {
    pattern: /\b1[3-9]\d{9}\b/g,
    replace: (match) => `${match.slice(0, 3)}****${match.slice(7)}`,
  },
  {
    pattern: /[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g,
    replace: (match) => {
      const [user, domain] = match.split("@");
      return `${user.slice(0, 1)}***@${domain}`;
    },
  },
  {
    pattern: /\b\d{17}[\dXx]\b/g,
    replace: (match) =>
      `${match.slice(0, 3)}${"*".repeat(11)}${match.slice(-3)}`,
  },
  {
    pattern: /\b\d{16,19}\b/g,
    replace: (match) =>
      `${match.slice(0, 4)}${"*".repeat(Math.max(match.length - 8, 0))}${match.slice(-4)}`,
  },
];

/** 文本中是否包含会被脱敏的敏感信息。 */
export function hasSensitive(text: string): boolean {
  if (!text) return false;
  return RULES.some((rule) => {
    rule.pattern.lastIndex = 0;
    return rule.pattern.test(text);
  });
}

/** 按规则遮蔽文本中的敏感信息；空串原样返回。 */
export function maskSensitive(text: string): string {
  if (!text) return text;
  return RULES.reduce((result, rule) => {
    rule.pattern.lastIndex = 0;
    return result.replace(rule.pattern, rule.replace);
  }, text);
}
