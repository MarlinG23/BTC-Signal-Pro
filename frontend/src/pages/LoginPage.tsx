/**
 * Login screen. Accounts are created by the owner, so there is no sign-up.
 */

import { useState, type FormEvent } from "react";
import { LogIn } from "lucide-react";
import { useAuth } from "../context/AuthContext";

const INPUT_CLASS =
  "w-full bg-brand-dark border border-brand-border rounded-lg px-3 py-2.5 text-white focus:outline-none focus:border-brand-green/60";

export function LoginPage() {
  const { login } = useAuth();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await login(username, password);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Login failed");
      setSubmitting(false);
    }
  };

  return (
    <main className="min-h-screen flex items-center justify-center px-4 bg-brand-dark">
      <div className="w-full max-w-sm">
        <div className="flex items-center gap-3 mb-6">
          <div className="w-10 h-10 rounded-xl bg-brand-green/10 border border-brand-green/30 flex items-center justify-center">
            <span className="text-brand-green text-lg font-bold">₿</span>
          </div>
          <div>
            <h1 className="text-xl font-bold tracking-tight">BTC Signal Pro</h1>
            <p className="text-brand-muted text-xs">Private access</p>
          </div>
        </div>

        <form onSubmit={submit} className="card p-6 space-y-4">
          <div>
            <label htmlFor="username" className="block text-sm text-brand-muted mb-1.5">
              Username
            </label>
            <input
              id="username"
              className={INPUT_CLASS}
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              autoComplete="username"
              autoCapitalize="none"
              spellCheck={false}
              maxLength={64}
              autoFocus
              required
            />
          </div>
          <div>
            <label htmlFor="password" className="block text-sm text-brand-muted mb-1.5">
              Password
            </label>
            <input
              id="password"
              type="password"
              className={INPUT_CLASS}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
              maxLength={256}
              required
            />
          </div>
          {error && (
            <p role="alert" className="text-red-400 text-sm">
              {error}
            </p>
          )}
          <button
            type="submit"
            disabled={submitting}
            className="w-full flex items-center justify-center gap-2 rounded-lg px-4 py-2.5 text-sm font-medium bg-brand-green/20 text-brand-green border border-brand-green/30 hover:bg-brand-green/30 disabled:opacity-50 transition-colors"
          >
            <LogIn className="w-4 h-4" />
            {submitting ? "Logging in…" : "Log in"}
          </button>
        </form>
        <p className="text-brand-muted text-xs text-center mt-4">
          Need access or a new password? Ask the owner.
        </p>
      </div>
    </main>
  );
}
