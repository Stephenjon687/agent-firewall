import { StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { api } from "./api";
import { Icon } from "./components";
import Approvals from "./views/Approvals";
import AuditLog from "./views/AuditLog";
import Evaluation from "./views/Evaluation";
import LiveReplay from "./views/LiveReplay";
import "./styles.css";

const TABS = {
  replay: { label: "Live Replay", View: LiveReplay },
  approvals: { label: "Approvals", View: Approvals },
  evaluation: { label: "Evaluation", View: Evaluation },
  audit: { label: "Audit Log", View: AuditLog },
} as const;
type Tab = keyof typeof TABS;

function App() {
  const [tab, setTab] = useState<Tab>((location.hash.slice(1) as Tab) in TABS ? (location.hash.slice(1) as Tab) : "replay");
  const [resetKey, setResetKey] = useState(0);
  const [resetting, setResetting] = useState(false);
  const { View } = TABS[tab];

  useEffect(() => {
    const onHash = () => {
      const t = location.hash.slice(1) as Tab;
      if (t in TABS) setTab(t);
    };
    addEventListener("hashchange", onHash);
    return () => removeEventListener("hashchange", onHash);
  }, []);

  const go = (t: Tab) => {
    setTab(t);
    history.replaceState(null, "", `#${t}`);
  };

  const reset = async () => {
    setResetting(true);
    try {
      await api.reset();
      setResetKey((k) => k + 1);
    } catch (e) {
      alert(`Reset failed: ${e instanceof Error ? e.message : e}`);
    } finally {
      setResetting(false);
    }
  };

  return (
    <>
      <header className="header">
        <div className="brand">
          <span className="brand-logo">
            <svg viewBox="0 0 32 32" width="24" height="24" aria-hidden>
              <path d="M16 3 5 7.5v7.3c0 6.8 4.6 12.2 11 13.7 6.4-1.5 11-6.9 11-13.7V7.5z" fill="#fff" />
              <path d="m11 16 3.5 3.5L21.5 12.5" stroke="#4f46e5" strokeWidth="3" fill="none" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </span>
          <div>
            <div className="brand-name">Agent Firewall</div>
            <div className="brand-sub">Monitoring an AI assistant for a fictional community makerspace</div>
          </div>
        </div>
        <nav className="tabs" role="tablist">
          {(Object.keys(TABS) as Tab[]).map((t) => (
            <button key={t} role="tab" aria-selected={tab === t} className={`tab ${tab === t ? "active" : ""}`} onClick={() => go(t)}>
              <Icon name={t} size={18} />
              {TABS[t].label}
            </button>
          ))}
        </nav>
        <div className="header-right">
          <span className="sim-pill">Simulated data</span>
          <button className="btn btn-small btn-ghost" onClick={reset} disabled={resetting}>
            {resetting ? "Resetting…" : "↺ Reset demo"}
          </button>
        </div>
      </header>
      <main>
        <View key={`${tab}-${resetKey}`} />
      </main>
    </>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
