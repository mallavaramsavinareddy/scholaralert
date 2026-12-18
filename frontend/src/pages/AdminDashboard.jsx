import { useEffect, useState } from "react";
import { RefreshCw, Upload, Check, X, PlusCircle } from "lucide-react";
import api from "../api/client";
import Layout from "../components/Layout";
import { EmailStatusBadge, ProvenanceBadge } from "../components/Badges";
import { safeExternalUrl } from "../utils/url";

export default function AdminDashboard() {
  const [tab, setTab] = useState("sources");
  const [overview, setOverview] = useState(null);
  const [sources, setSources] = useState([]);
  const [scholarships, setScholarships] = useState([]);
  const [logs, setLogs] = useState([]);
  const [users, setUsers] = useState([]);
  const [notifs, setNotifs] = useState([]);
  const [toast, setToast] = useState("");
  const [syncing, setSyncing] = useState(false);

  const [manual, setManual] = useState({
    source_id: "",
    source_identifier: "",
    scholarship_name: "",
    provider: "",
    official_source_url: "",
    official_application_url: "",
    minimum_cgpa: "",
    maximum_family_income: "",
    eligible_courses: "",
    eligible_states: "",
    application_deadline: "",
    verification_status: "VERIFIED_IMPORT",
  });

  const [pdfForm, setPdfForm] = useState({
    source_id: "",
    scholarship_name: "",
    provider: "",
    official_source_url: "",
    file: null,
  });

  const loadAll = async () => {
    const [ov, sr, sc, lg, us, nf] = await Promise.all([
      api.get("/admin/overview"),
      api.get("/admin/sources"),
      api.get("/admin/scholarships"),
      api.get("/admin/monitoring-logs"),
      api.get("/admin/users"),
      api.get("/admin/notifications"),
    ]);
    setOverview(ov.data);
    setSources(sr.data);
    setScholarships(sc.data);
    setLogs(lg.data);
    setUsers(us.data);
    setNotifs(nf.data);
    if (sr.data.length > 0 && !manual.source_id) {
      const def = sr.data.find((x) => x.adapter_type === "manual") || sr.data[0];
      setManual((m) => ({ ...m, source_id: def.id }));
      setPdfForm((p) => ({ ...p, source_id: def.id }));
    }
  };

  useEffect(() => {
    loadAll();
  }, []);

  const syncSource = async (id) => {
    setSyncing(true);
    setToast("");
    try {
      const { data } = await api.post(`/admin/sources/${id}/sync`);
      setToast(`Sync finished (${data.status}): fetched ${data.records_fetched}, new ${data.records_new}, updated ${data.records_updated}.`);
      await loadAll();
    } catch (e) {
      setToast(e.response?.data?.detail || "Sync failed.");
    } finally {
      setSyncing(false);
    }
  };

  const syncAll = async () => {
    setSyncing(true);
    setToast("");
    try {
      const { data } = await api.post("/admin/sources/sync-all");
      setToast(`Synced ${data.sources_checked} enabled source(s). Check Monitoring Logs for details.`);
      await loadAll();
    } catch (e) {
      setToast(e.response?.data?.detail || "Sync-all failed.");
    } finally {
      setSyncing(false);
    }
  };

  const reviewRecord = async (id, decision) => {
    await api.post(`/admin/scholarships/${id}/review`, { decision });
    setToast(`Scholarship ${decision === "APPROVE" ? "approved & matched" : "rejected"}.`);
    await loadAll();
  };

  const createManual = async (e) => {
    e.preventDefault();
    setToast("");
    try {
      const splitList = (v) => (v.trim() ? v.split(",").map((x) => x.trim()).filter(Boolean) : null);
      await api.post("/admin/scholarships", {
        ...manual,
        minimum_cgpa: manual.minimum_cgpa === "" ? null : Number(manual.minimum_cgpa),
        maximum_family_income: manual.maximum_family_income === "" ? null : Number(manual.maximum_family_income),
        eligible_courses: splitList(manual.eligible_courses),
        eligible_states: splitList(manual.eligible_states),
        application_deadline: manual.application_deadline || null,
        official_application_url: manual.official_application_url || manual.official_source_url,
      });
      setToast("Scholarship saved.");
      setManual({ ...manual, source_identifier: "", scholarship_name: "", provider: "" });
      await loadAll();
    } catch (err) {
      setToast(err.response?.data?.detail || "Failed to save scholarship.");
    }
  };

  const uploadPdf = async (e) => {
    e.preventDefault();
    if (!pdfForm.file) return;
    const fd = new FormData();
    fd.append("source_id", pdfForm.source_id);
    fd.append("scholarship_name", pdfForm.scholarship_name);
    fd.append("provider", pdfForm.provider);
    fd.append("official_source_url", pdfForm.official_source_url);
    fd.append("file", pdfForm.file);
    try {
      const { data } = await api.post("/admin/scholarships/upload-pdf", fd, {
        headers: { "Content-Type": "multipart/form-data" },
      });
      setToast(data.message);
      await loadAll();
    } catch (err) {
      setToast(err.response?.data?.detail || "PDF upload failed.");
    }
  };

  return (
    <Layout>
      <div className="flex flex-wrap items-center justify-between gap-3 mb-6">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Administrator Console</h1>
          <p className="text-sm text-slate-500">Manage official sources, verify imports, parse PDF circulars, and audit notifications.</p>
        </div>
        <button disabled={syncing} onClick={syncAll} className="btn-primary">
          <RefreshCw className={`h-4 w-4 ${syncing ? "animate-spin" : ""}`} /> Sync Enabled Sources
        </button>
      </div>

      {toast && (
        <div className="mb-4 rounded-lg bg-brand-50 border border-brand-200 px-4 py-2 text-sm text-brand-700">{toast}</div>
      )}

      {overview && (
        <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-6 gap-3 mb-6">
          {[
            ["Users", overview.total_users],
            ["Verified Users", overview.verified_users],
            ["Pending Review", overview.pending_review],
            ["Verified Imports", overview.verified_imports],
            ["Emails Sent", overview.emails_sent],
            ["Emails Dry Run", overview.emails_dry_run],
          ].map(([label, val]) => (
            <div key={label} className="card p-4">
              <div className="text-xl font-bold text-slate-900">{val}</div>
              <div className="text-xs text-slate-500">{label}</div>
            </div>
          ))}
        </div>
      )}

      <div className="flex flex-wrap gap-2 mb-5 border-b border-slate-200 pb-3">
        {[
          ["sources", "Data Sources"],
          ["scholarships", "Scholarships & Queue"],
          ["import", "Manual / PDF Import"],
          ["logs", "Monitoring Logs"],
          ["users", "Registered Users"],
          ["notifications", "Email Logs"],
        ].map(([k, label]) => (
          <button
            key={k}
            onClick={() => setTab(k)}
            className={`px-3 py-1.5 rounded-lg text-sm font-medium ${tab === k ? "bg-brand-600 text-white" : "bg-white border border-slate-200 text-slate-700 hover:bg-slate-50"}`}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === "sources" && (
        <div className="card overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs text-slate-500 uppercase">
              <tr>
                <th className="p-3">Source</th>
                <th className="p-3">Method</th>
                <th className="p-3">Access</th>
                <th className="p-3">robots.txt</th>
                <th className="p-3">Last Sync</th>
                <th className="p-3">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {sources.map((s) => (
                <tr key={s.id}>
                  <td className="p-3">
                    <div className="font-medium text-slate-900">{s.name}</div>
                    {safeExternalUrl(s.official_url) ? (
                      <a href={safeExternalUrl(s.official_url)} target="_blank" rel="noopener noreferrer" className="text-xs text-brand-600 hover:underline">{s.official_url}</a>
                    ) : (
                      <span className="text-xs text-rose-600">Invalid URL</span>
                    )}
                    {s.last_error && <div className="text-[11px] text-rose-600 mt-0.5">{s.last_error}</div>}
                  </td>
                  <td className="p-3 text-xs font-mono">{s.retrieval_method}</td>
                  <td className="p-3 text-xs">{s.access_status}</td>
                  <td className="p-3 text-xs">{s.robots_txt_status || "-"}</td>
                  <td className="p-3 text-xs text-slate-500">{s.last_successful_sync_at ? new Date(s.last_successful_sync_at).toLocaleString() : "Never"}</td>
                  <td className="p-3">
                    <button disabled={syncing} onClick={() => syncSource(s.id)} className="btn-secondary text-xs py-1 px-2.5">
                      Run Sync
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === "scholarships" && (
        <div className="card overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs text-slate-500 uppercase">
              <tr>
                <th className="p-3">Scholarship</th>
                <th className="p-3">Method</th>
                <th className="p-3">Status</th>
                <th className="p-3">Deadline</th>
                <th className="p-3">Review</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {scholarships.map((s) => (
                <tr key={s.id}>
                  <td className="p-3">
                    <div className="font-medium text-slate-900">{s.scholarship_name}</div>
                    <div className="text-xs text-slate-500">{s.provider} • {s.source_identifier}</div>
                  </td>
                  <td className="p-3 text-xs font-mono">{s.retrieval_method}</td>
                  <td className="p-3"><ProvenanceBadge status={s.verification_status} /></td>
                  <td className="p-3 text-xs">{s.application_deadline || "NULL"}</td>
                  <td className="p-3">
                    {s.verification_status === "PENDING_REVIEW" && (
                      <div className="flex gap-2">
                        <button onClick={() => reviewRecord(s.id, "APPROVE")} className="inline-flex items-center gap-1 rounded bg-emerald-600 text-white px-2 py-1 text-xs">
                          <Check className="h-3 w-3" /> Approve
                        </button>
                        <button onClick={() => reviewRecord(s.id, "REJECT")} className="inline-flex items-center gap-1 rounded bg-rose-600 text-white px-2 py-1 text-xs">
                          <X className="h-3 w-3" /> Reject
                        </button>
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === "import" && (
        <div className="grid lg:grid-cols-2 gap-6">
          <form onSubmit={createManual} className="card p-6 space-y-3">
            <h2 className="font-semibold text-slate-900 flex items-center gap-2"><PlusCircle className="h-4 w-4 text-brand-600" /> Add Scholarship Manually</h2>
            <select className="input-field" value={manual.source_id} onChange={(e) => setManual({ ...manual, source_id: e.target.value })}>
              {sources.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
            <input required className="input-field" placeholder="Stable Source Identifier (e.g., nsp-csss-2026)" value={manual.source_identifier} onChange={(e) => setManual({ ...manual, source_identifier: e.target.value })} />
            <input required className="input-field" placeholder="Scholarship Name" value={manual.scholarship_name} onChange={(e) => setManual({ ...manual, scholarship_name: e.target.value })} />
            <input className="input-field" placeholder="Provider / Ministry" value={manual.provider} onChange={(e) => setManual({ ...manual, provider: e.target.value })} />
            <input required className="input-field" placeholder="Official Source URL" value={manual.official_source_url} onChange={(e) => setManual({ ...manual, official_source_url: e.target.value })} />
            <div className="grid grid-cols-2 gap-3">
              <input className="input-field" type="number" step="any" placeholder="Min CGPA (optional)" value={manual.minimum_cgpa} onChange={(e) => setManual({ ...manual, minimum_cgpa: e.target.value })} />
              <input className="input-field" type="number" step="any" placeholder="Max Income INR (optional)" value={manual.maximum_family_income} onChange={(e) => setManual({ ...manual, maximum_family_income: e.target.value })} />
            </div>
            <input className="input-field" placeholder="Eligible courses (comma-separated)" value={manual.eligible_courses} onChange={(e) => setManual({ ...manual, eligible_courses: e.target.value })} />
            <input className="input-field" placeholder="Eligible states (comma-separated)" value={manual.eligible_states} onChange={(e) => setManual({ ...manual, eligible_states: e.target.value })} />
            <div className="grid grid-cols-2 gap-3">
              <input className="input-field" type="date" value={manual.application_deadline} onChange={(e) => setManual({ ...manual, application_deadline: e.target.value })} />
              <select className="input-field" value={manual.verification_status} onChange={(e) => setManual({ ...manual, verification_status: e.target.value })}>
                <option value="VERIFIED_IMPORT">VERIFIED_IMPORT</option>
                <option value="PENDING_REVIEW">PENDING_REVIEW</option>
                <option value="TEST_FIXTURE">TEST_FIXTURE</option>
              </select>
            </div>
            <button type="submit" className="btn-primary w-full">Save Scholarship</button>
          </form>

          <form onSubmit={uploadPdf} className="card p-6 space-y-3 h-fit">
            <h2 className="font-semibold text-slate-900 flex items-center gap-2"><Upload className="h-4 w-4 text-brand-600" /> Upload Official PDF Circular</h2>
            <p className="text-xs text-slate-500">Extracts candidate eligibility fields using PyMuPDF / pdfplumber. Always queued as PENDING_REVIEW for manual verification.</p>
            <select className="input-field" value={pdfForm.source_id} onChange={(e) => setPdfForm({ ...pdfForm, source_id: e.target.value })}>
              {sources.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
            <input required className="input-field" placeholder="Scholarship Name" value={pdfForm.scholarship_name} onChange={(e) => setPdfForm({ ...pdfForm, scholarship_name: e.target.value })} />
            <input className="input-field" placeholder="Provider / Department" value={pdfForm.provider} onChange={(e) => setPdfForm({ ...pdfForm, provider: e.target.value })} />
            <input required className="input-field" placeholder="Official Source URL" value={pdfForm.official_source_url} onChange={(e) => setPdfForm({ ...pdfForm, official_source_url: e.target.value })} />
            <input required type="file" accept="application/pdf" className="input-field" onChange={(e) => setPdfForm({ ...pdfForm, file: e.target.files?.[0] || null })} />
            <button type="submit" className="btn-primary w-full">Upload & Extract Candidates</button>
          </form>
        </div>
      )}

      {tab === "logs" && (
        <div className="card overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="bg-slate-50 text-left text-slate-500 uppercase">
              <tr>
                <th className="p-3">Time</th>
                <th className="p-3">Source</th>
                <th className="p-3">Status</th>
                <th className="p-3">Fetched / New / Updated</th>
                <th className="p-3">Details</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {logs.map((l) => (
                <tr key={l.id}>
                  <td className="p-3">{new Date(l.started_at).toLocaleString()}</td>
                  <td className="p-3 font-medium">{l.source_name}</td>
                  <td className="p-3 font-mono">{l.status}</td>
                  <td className="p-3">{l.records_fetched} / {l.records_new} / {l.records_updated}</td>
                  <td className="p-3 text-slate-500">{l.error_message || "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === "users" && (
        <div className="card overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="bg-slate-50 text-left text-slate-500 uppercase">
              <tr>
                <th className="p-3">Name</th>
                <th className="p-3">Email</th>
                <th className="p-3">Course / State</th>
                <th className="p-3">Verified</th>
                <th className="p-3">Role</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {users.map((u) => (
                <tr key={u.id}>
                  <td className="p-3 font-medium">{u.full_name}</td>
                  <td className="p-3">{u.email}</td>
                  <td className="p-3">{u.course || "-"} / {u.state || "-"}</td>
                  <td className="p-3">{u.is_email_verified ? "Yes" : "No"}</td>
                  <td className="p-3">{u.is_admin ? "ADMIN" : "STUDENT"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === "notifications" && (
        <div className="card overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="bg-slate-50 text-left text-slate-500 uppercase">
              <tr>
                <th className="p-3">Recipient</th>
                <th className="p-3">Type</th>
                <th className="p-3">Subject</th>
                <th className="p-3">Provider</th>
                <th className="p-3">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {notifs.map((n) => (
                <tr key={n.id}>
                  <td className="p-3">{n.user_email}</td>
                  <td className="p-3 font-mono">{n.notification_type}</td>
                  <td className="p-3">{n.subject}</td>
                  <td className="p-3 font-mono">{n.provider}</td>
                  <td className="p-3"><EmailStatusBadge status={n.status} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Layout>
  );
}
