import { useEffect, useState } from "react";
import api from "../api/client";
import Layout from "../components/Layout";
import { EmailStatusBadge } from "../components/Badges";

export default function Notifications() {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    api
      .get("/notifications")
      .then((res) => setItems(res.data))
      .catch(() => setError("Could not load notifications."))
      .finally(() => setLoading(false));
  }, []);

  return (
    <Layout>
      <h1 className="text-2xl font-bold text-slate-900 mb-1">Notification History</h1>
      <p className="text-sm text-slate-500 mb-6">
        Transparent email log. Items marked <strong>Dry Run</strong> were logged locally because Brevo credentials are not configured yet.
      </p>

      {loading ? (
        <div className="text-sm text-slate-500">Loading notifications...</div>
      ) : error ? (
        <div className="text-sm text-rose-600">{error}</div>
      ) : items.length === 0 ? (
        <div className="card p-10 text-center text-sm text-slate-500">No notifications recorded yet.</div>
      ) : (
        <div className="card divide-y divide-slate-100">
          {items.map((n) => (
            <div key={n.id} className="p-4">
              <div className="flex flex-wrap items-center justify-between gap-2 mb-1">
                <div className="font-semibold text-sm text-slate-900">{n.subject}</div>
                <div className="flex items-center gap-2">
                  <span className="text-[11px] font-mono text-slate-500">{n.provider}</span>
                  <EmailStatusBadge status={n.status} />
                </div>
              </div>
              <p className="text-xs text-slate-600 line-clamp-2 mb-1">{n.body_preview}</p>
              <div className="text-[11px] text-slate-400">
                {n.notification_type} • {new Date(n.created_at).toLocaleString()}
                {n.last_error && <span className="text-amber-700 ml-2">({n.last_error})</span>}
              </div>
            </div>
          ))}
        </div>
      )}
    </Layout>
  );
}
