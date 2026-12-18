import { useState } from "react";
import { useNavigate } from "react-router-dom";
import api from "../api/client";
import Layout from "../components/Layout";
import { useAuth } from "../context/AuthContext";

export default function Settings() {
  const { user, refreshUser, logout } = useAuth();
  const navigate = useNavigate();
  const [consent, setConsent] = useState(user?.consent_email_notifications ?? true);
  const [prefs, setPrefs] = useState(
    user?.notification_preferences || {
      new_matches: true,
      eligibility_changes: true,
      deadline_extensions: true,
      deadline_reminder_30d: true,
      deadline_reminder_7d: true,
    }
  );
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);

  const save = async () => {
    if (saving || deleting) return;
    setMsg("");
    setError("");
    setSaving(true);
    try {
      await api.put("/auth/settings", {
        consent_email_notifications: consent,
        notification_preferences: prefs,
      });
      await refreshUser();
      setMsg("Notification preferences saved.");
    } catch (err) {
      setError(err.response?.data?.detail || "Failed to save notification preferences. Please try again.");
    } finally {
      setSaving(false);
    }
  };

  const deleteAccount = async () => {
    if (deleting || saving) return;
    if (!window.confirm("Permanently delete your ScholarAlert account and profile data? This cannot be undone.")) return;
    setMsg("");
    setError("");
    setDeleting(true);
    try {
      await api.delete("/auth/account");
      logout();
      navigate("/");
    } catch (err) {
      setError(err.response?.data?.detail || "Failed to delete your account. Please try again.");
    } finally {
      setDeleting(false);
    }
  };

  return (
    <Layout>
      <h1 className="text-2xl font-bold text-slate-900 mb-6">Settings & Privacy</h1>
      {msg && <div className="mb-4 rounded-lg bg-emerald-50 border border-emerald-200 px-4 py-2 text-sm text-emerald-700">{msg}</div>}
      {error && <div className="mb-4 rounded-lg bg-rose-50 border border-rose-200 px-4 py-2 text-sm text-rose-700">{error}</div>}

      <div className="card p-6 mb-6 space-y-4">
        <h2 className="text-base font-semibold text-slate-900">Email Notification Preferences</h2>
        <label className="flex items-center gap-2 text-sm font-medium text-slate-800">
          <input type="checkbox" checked={consent} disabled={saving || deleting} onChange={(e) => setConsent(e.target.checked)} />
          Enable automated scholarship email notifications
        </label>
        <div className="pl-6 space-y-2 text-sm text-slate-600">
          {[
            ["new_matches", "New matching scholarships"],
            ["eligibility_changes", "Eligibility criteria changes"],
            ["deadline_extensions", "Deadline extensions & reopenings"],
            ["deadline_reminder_30d", "30-day deadline reminders"],
            ["deadline_reminder_7d", "7-day deadline reminders"],
          ].map(([key, label]) => (
            <label key={key} className="flex items-center gap-2">
              <input
                type="checkbox"
                disabled={saving || deleting}
                checked={!!prefs[key]}
                onChange={(e) => setPrefs({ ...prefs, [key]: e.target.checked })}
              />
              {label}
            </label>
          ))}
        </div>
        <button onClick={save} disabled={saving || deleting} className="btn-primary">
          {saving ? "Saving..." : "Save Preferences"}
        </button>
      </div>

      <div className="card p-6 border-rose-200">
        <h2 className="text-base font-semibold text-rose-700 mb-1">Delete Account</h2>
        <p className="text-xs text-slate-600 mb-4">Permanently erase your student profile, matches, and notification history.</p>
        <button
          onClick={deleteAccount}
          disabled={deleting || saving}
          className="rounded-lg bg-rose-600 text-white px-4 py-2 text-sm font-medium hover:bg-rose-700 disabled:opacity-50"
        >
          {deleting ? "Deleting Account..." : "Delete My Account Permanently"}
        </button>
      </div>
    </Layout>
  );
}
