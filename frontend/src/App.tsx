import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider, useAuth } from "./context/AuthContext";
import { LiveDataProvider } from "./context/LiveDataContext";
import { AppLayout } from "./layout/AppLayout";
import { AccessPage } from "./pages/AccessPage";
import { LivePage } from "./pages/LivePage";
import { IndicatorsPage } from "./pages/IndicatorsPage";
import { HistoryPage } from "./pages/HistoryPage";
import { LoginPage } from "./pages/LoginPage";
import { NewsPage } from "./pages/NewsPage";
import { ResearchPage } from "./pages/ResearchPage";

function ProtectedApp() {
  const { state, retry } = useAuth();

  if (state.status === "anonymous") return <LoginPage />;
  if (state.status !== "authenticated") {
    return (
      <main className="min-h-screen flex flex-col items-center justify-center gap-4 px-4 text-brand-muted text-sm">
        {state.status === "loading" ? (
          <p>Loading…</p>
        ) : (
          <>
            <p role="alert">Can't reach the server right now.</p>
            <button
              type="button"
              onClick={retry}
              className="rounded-lg px-4 py-2 border border-brand-border text-white hover:bg-brand-border/40"
            >
              Try again
            </button>
          </>
        )}
      </main>
    );
  }

  return (
    <LiveDataProvider>
      <Routes>
        <Route element={<AppLayout />}>
          <Route path="/" element={<LivePage />} />
          <Route path="/indicators" element={<IndicatorsPage />} />
          <Route path="/history" element={<HistoryPage />} />
          <Route path="/news" element={<NewsPage />} />
          <Route path="/research" element={<ResearchPage />} />
          {state.user.role === "owner" && <Route path="/access" element={<AccessPage />} />}
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </LiveDataProvider>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <ProtectedApp />
      </AuthProvider>
    </BrowserRouter>
  );
}
