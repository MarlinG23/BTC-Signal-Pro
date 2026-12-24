/** Shows who is logged in, with a log-out button. */

import { useState } from "react";
import { LogOut } from "lucide-react";
import { useAuth, useCurrentUser } from "../context/AuthContext";

export function AccountControls() {
  const { logout } = useAuth();
  const { username } = useCurrentUser();
  const [failed, setFailed] = useState(false);

  return (
    <div className="flex items-center gap-3 text-xs">
      <span className="text-brand-muted truncate max-w-[12rem]">{username}</span>
      <button
        type="button"
        onClick={() => logout().catch(() => setFailed(true))}
        className="flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-brand-muted hover:text-white hover:bg-brand-border/40 transition-colors"
      >
        <LogOut className="w-3.5 h-3.5" />
        {failed ? "Log out failed, retry" : "Log out"}
      </button>
    </div>
  );
}
