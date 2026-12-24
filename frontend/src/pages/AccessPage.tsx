/**
 * Owner-only: add people, reset their password, or remove them.
 */

import { useState, type FormEvent } from "react";
import { Check, Copy, KeyRound, UserMinus, UserPlus, Users } from "lucide-react";
import { useApi } from "../hooks/useApi";
import { ApiError, apiRequest } from "../utils/api";

interface Account {
  id: number;
  username: string;
  role: "owner" | "member";
  created_at: string | null;
}

type IssuedLogin = Account & { password: string };
type PendingAction = { id: number; kind: "reset" | "remove" };

const BUTTON_CLASS =
  "flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium border transition-colors disabled:opacity-50";
const NEUTRAL = "border-brand-border text-brand-muted hover:text-white hover:bg-brand-border/40";
const DANGER = "border-red-400/40 text-red-400 bg-red-400/10 hover:bg-red-400/20";

function errorText(err: unknown): string {
  if (err instanceof ApiError && err.status === 422) {
    return "Use 3–64 letters, numbers or . _ @ + - and no spaces.";
  }
  return err instanceof Error ? err.message : "Something went wrong";
}

function IssuedPassword({ issued, onDone }: { issued: IssuedLogin; onDone: () => void }) {
  const [copied, setCopied] = useState(false);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(issued.password);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  };

  return (
    <div
      role="status"
      className="bg-brand-green/10 border border-brand-green/30 rounded-lg p-4 mb-4 space-y-3"
    >
      <p className="text-sm">
        Password for <strong>{issued.username}</strong>. It is shown only once, so send it to
        them privately now.
      </p>
      <div className="flex items-center gap-2 flex-wrap">
        <code className="bg-brand-dark border border-brand-border rounded-lg px-3 py-1.5 text-sm break-all">
          {issued.password}
        </code>
        <button type="button" onClick={copy} className={`${BUTTON_CLASS} ${NEUTRAL}`}>
          {copied ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
          {copied ? "Copied" : "Copy"}
        </button>
        <button type="button" onClick={onDone} className={`${BUTTON_CLASS} ${NEUTRAL}`}>
          Done
        </button>
      </div>
    </div>
  );
}

export function AccessPage() {
  const { data: accounts, error: loadError, refetch } = useApi<Account[]>("/api/users");
  const [username, setUsername] = useState("");
  const [issued, setIssued] = useState<IssuedLogin | null>(null);
  const [pending, setPending] = useState<PendingAction | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await action();
      refetch();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setPending(null);
      setBusy(false);
    }
  };

  const addMember = (event: FormEvent) => {
    event.preventDefault();
    void run(async () => {
      setIssued(
        await apiRequest<IssuedLogin>("/api/users", { method: "POST", body: { username } })
      );
      setUsername("");
    });
  };

  const confirmPending = (account: Account, kind: PendingAction["kind"]) =>
    run(async () => {
      if (kind === "remove") {
        await apiRequest(`/api/users/${account.id}`, { method: "DELETE" });
        setIssued((current) => (current?.id === account.id ? null : current));
      } else {
        setIssued(
          await apiRequest<IssuedLogin>(`/api/users/${account.id}/reset-password`, {
            method: "POST",
          })
        );
      }
    });

  const message = error ?? loadError;

  return (
    <div className="card">
      <div className="flex items-center gap-2 mb-4">
        <Users className="w-4 h-4 text-brand-muted" />
        <h2 className="text-sm font-semibold text-brand-muted uppercase tracking-wider">
          People with access
        </h2>
      </div>

      <form onSubmit={addMember} className="flex items-center gap-2 mb-4 flex-wrap">
        <input
          aria-label="New username"
          placeholder="New username"
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          autoCapitalize="none"
          autoComplete="off"
          spellCheck={false}
          maxLength={64}
          required
          className="flex-1 min-w-[10rem] bg-brand-dark border border-brand-border rounded-lg px-3 py-1.5 text-sm text-white focus:outline-none focus:border-brand-green/60"
        />
        <button
          type="submit"
          disabled={busy}
          className={`${BUTTON_CLASS} border-brand-green/30 bg-brand-green/20 text-brand-green hover:bg-brand-green/30`}
        >
          <UserPlus className="w-3.5 h-3.5" />
          Add person
        </button>
      </form>

      {message && (
        <p role="alert" className="text-red-400 text-sm mb-4">
          {message}
        </p>
      )}
      {issued && (
        <IssuedPassword key={issued.password} issued={issued} onDone={() => setIssued(null)} />
      )}

      <ul className="divide-y divide-brand-border">
        {(accounts ?? []).map((account) => {
          const confirming = pending?.id === account.id ? pending.kind : null;
          return (
            <li
              key={account.id}
              className="flex items-center justify-between gap-3 py-3 flex-wrap"
            >
              <div>
                <p className="text-sm break-all">{account.username}</p>
                <p className="text-brand-muted text-xs">
                  {account.role === "owner" ? "Owner · managed in Railway" : "Member"}
                </p>
              </div>
              {account.role === "member" &&
                (confirming ? (
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void confirmPending(account, confirming)}
                      className={`${BUTTON_CLASS} ${DANGER}`}
                    >
                      {confirming === "remove" ? "Confirm remove" : "Confirm reset"}
                    </button>
                    <button
                      type="button"
                      onClick={() => setPending(null)}
                      className={`${BUTTON_CLASS} ${NEUTRAL}`}
                    >
                      Cancel
                    </button>
                  </div>
                ) : (
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setPending({ id: account.id, kind: "reset" })}
                      className={`${BUTTON_CLASS} ${NEUTRAL}`}
                    >
                      <KeyRound className="w-3.5 h-3.5" />
                      Reset password
                    </button>
                    <button
                      type="button"
                      onClick={() => setPending({ id: account.id, kind: "remove" })}
                      className={`${BUTTON_CLASS} ${NEUTRAL}`}
                    >
                      <UserMinus className="w-3.5 h-3.5" />
                      Remove
                    </button>
                  </div>
                ))}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
