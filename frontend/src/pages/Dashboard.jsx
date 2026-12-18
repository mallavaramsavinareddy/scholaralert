import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Bell, CalendarClock, CheckCircle2, Sparkles, TrendingUp, AlertCircle } from "lucide-react";
import api from "../api/client";
import Layout from "../components/Layout";
import ScholarshipCard from "../components/ScholarshipCard";

export default function Dashboard() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    api
      .get("/scholarships/dashboard/summary")
      .then((res) => setData(res.data))
      .catch(() => setError("Could not load dashboard summary."))
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <Layout><div className="text-sm text-slate-500">Loading dashboard...</div></Layout>;
  if (error) return <Layout><div className="text-sm text-rose-600">{error}</div></Layout>;

  const stats = [
    { label: "Total Matching", value: data.total_matching, icon: CheckCircle2, color: "text-brand-600 bg-brand-50" },
    { label: "Fully Eligible", value: data.eligible_count, icon: TrendingUp, color: "text-emerald-600 bg-emerald-50" },
    { label: "New (Last 7 Days)", value: data.newly_discovered, icon: Sparkles, color: "text-indigo-600 bg-indigo-50" },
    { label: "Accepting Applications", value: data.accepting_applications, icon: AlertCircle, color: "text-sky-600 bg-sky-50" },
    { label: "Closing Soon (30d)", value: data.upcoming_deadlines_count, icon: CalendarClock, color: "text-amber-600 bg-amber-50" },
    { label: "Alerts Logged", value: data.notified_count, icon: Bell, color: "text-slate-600 bg-slate-100" },
  ];

  return (
    <Layout>
      <div className="flex flex-wrap items-center justify-between gap-3 mb-6">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Student Dashboard</h1>
          <p className="text-sm text-slate-500">Your proactive scholarship intelligence overview.</p>
        </div>
        <Link to="/profile" className="btn-primary">Update My Profile</Link>
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-3 gap-4 mb-8">
        {stats.map(({ label, value, icon: Icon, color }) => (
          <div key={label} className="card p-5 flex items-center gap-4">
            <div className={`h-11 w-11 rounded-xl flex items-center justify-center ${color}`}>
              <Icon className="h-5 w-5" />
            </div>
            <div>
              <div className="text-2xl font-bold text-slate-900">{value}</div>
              <div className="text-xs text-slate-500">{label}</div>
            </div>
          </div>
        ))}
      </div>

      <div className="grid lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2">
          <div className="flex items-center justify-between mb-3">
            <h2 className="text-lg font-semibold text-slate-900">Upcoming Deadlines</h2>
            <Link to="/deadlines" className="text-xs font-medium text-brand-600 hover:underline">View Tracker</Link>
          </div>
          {data.upcoming_deadlines.length === 0 ? (
            <div className="card p-8 text-center text-sm text-slate-500">
              No verified or test scholarships with upcoming deadlines yet. Complete your profile or check the Admin Console to verify official circulars.
            </div>
          ) : (
            <div className="grid sm:grid-cols-2 gap-4">
              {data.upcoming_deadlines.map((s) => (
                <ScholarshipCard key={s.id} scholarship={s} />
              ))}
            </div>
          )}
        </div>

        <div>
          <h2 className="text-lg font-semibold text-slate-900 mb-3">Recent Changes Detected</h2>
          <div className="card divide-y divide-slate-100">
            {data.recent_changes.length === 0 ? (
              <div className="p-6 text-sm text-slate-500 text-center">No recent changes detected.</div>
            ) : (
              data.recent_changes.map((c) => (
                <div key={c.id} className="p-4 text-xs">
                  <div className="font-semibold text-slate-800 mb-0.5">
                    <Link to={`/scholarships/${c.scholarship_id}`} className="hover:text-brand-600">
                      {c.scholarship_name}
                    </Link>
                  </div>
                  <div className="text-slate-600">
                    <span className="font-medium text-brand-700">{c.change_type}</span> — {c.field_name}
                  </div>
                  <div className="text-slate-400 mt-1">{new Date(c.detected_at).toLocaleString()}</div>
                </div>
              ))
            )}
          </div>
        </div>
      </div>
    </Layout>
  );
}
