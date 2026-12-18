"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";

import { useAuth } from "@/components/auth-context";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

/** 与后端注册校验保持一致：字母、数字、下划线或中文。 */
const USERNAME_PATTERN = /^[A-Za-z0-9_\u4e00-\u9fa5]+$/;

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const router = useRouter();
  const { user, ready, login, register } = useAuth();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const isRegister = mode === "register";

  // 已登录时不再停留在登录/注册页
  useEffect(() => {
    if (ready && user) router.replace("/");
  }, [ready, user, router]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setError("");

    const name = username.trim();
    if (isRegister) {
      if (name.length < 3 || name.length > 32) {
        setError("用户名需为 3–32 个字符");
        return;
      }
      if (!USERNAME_PATTERN.test(name)) {
        setError("用户名只能包含字母、数字、下划线和中文");
        return;
      }
      if (password.length < 6 || password.length > 64) {
        setError("密码需为 6–64 个字符");
        return;
      }
    } else if (!name || !password) {
      setError("请输入用户名和密码");
      return;
    }

    setSubmitting(true);
    try {
      if (isRegister) await register(name, password);
      else await login(name, password);
      router.replace("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "请求失败");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <main className="flex min-h-screen items-center justify-center bg-parchment px-4">
      <div className="w-full max-w-[380px] rounded-[24px] border border-hairline bg-canvas p-7 shadow-[0_16px_48px_rgba(0,0,0,0.08)]">
        <h1 className="text-[22px] font-semibold text-ink">
          {isRegister ? "注册账号" : "登录"}
        </h1>
        <p className="mt-1 text-[13px] text-ink-muted">知识库问答</p>

        <form onSubmit={submit} className="mt-6 space-y-4">
          <label className="block">
            <span className="text-[12px] text-ink-muted">用户名</span>
            <Input
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              autoComplete="username"
              placeholder={isRegister ? "3–32 位字母、数字、下划线或中文" : "请输入用户名"}
              maxLength={32}
              className="mt-1.5"
            />
          </label>
          <label className="block">
            <span className="text-[12px] text-ink-muted">密码</span>
            <Input
              type="password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              autoComplete={isRegister ? "new-password" : "current-password"}
              placeholder={isRegister ? "至少 6 位" : "请输入密码"}
              maxLength={64}
              className="mt-1.5"
            />
          </label>

          {error ? <p className="text-[12px] leading-5 text-[#c8102e]">{error}</p> : null}

          <Button type="submit" disabled={submitting} className="w-full">
            {submitting ? (isRegister ? "注册中…" : "登录中…") : isRegister ? "注册并登录" : "登录"}
          </Button>
        </form>

        <p className="mt-5 text-center text-[13px] text-ink-muted">
          {isRegister ? (
            <>
              已有账号？
              <Link href="/login" className="text-action hover:underline">
                去登录
              </Link>
            </>
          ) : (
            <>
              还没有账号？
              <Link href="/register" className="text-action hover:underline">
                去注册
              </Link>
            </>
          )}
        </p>
      </div>
    </main>
  );
}
