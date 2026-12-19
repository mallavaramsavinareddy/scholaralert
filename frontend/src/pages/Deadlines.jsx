import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ExternalLink } from "lucide-react";
import api from "../api/client";
import Layout from "../components/Layout";
import { EligibilityBadge, ProvenanceBadge } from "../components/Badges";
import { safeExternalUrl } from "../utils/url";

export default function Deadlines() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api
      .get("/deadlines")
      .then((res) => setData(res.data))
      .catch(() => setError("Could not load upcoming deadlines."));
  }, []);

  const Section = ({ title, items, accent }) => (
    <div className="mb-8">
      <h2 className={`text-base font-semibold mb-3 ${accent}`}>{title} ({items.length})</h2>
      {items.length === 0 ? (
        <div className="card p-5 text-sm text-slate-500">None in this window.</div>
      ) : (
        <div className="card divide-y divide-slate-100">
          {items.map((s) => {
            const portalUrl = safeExternalUrl(s.official_application_url || s.official_source_url);
            return (
            <div key={s.id} className="p-4 flex flex-wrap items-center justify-between gap-3">
              <div>
                <Link to={`/scholarships/${s.id}`} className="font-medium text-slate-900 hover:text-brand-600">
                  {s.scholarship_name}
                </Link>
                <div className="flex items-center gap-2 mt-1">
                  <EligibilityBadge status={s.match_status} />
                  <ProvenanceBadge status={s.verification_status} />
                  {portalUrl && (
                    <a
                      href={portalUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 text-xs font-medium text-emerald-700 hover:underline"
                    >
                      Official Link <ExternalLink className="h-3 w-3" />
                    </a>
                  )}
                </div>
              </div>
              <div className="text-right text-sm">
                <div className="font-semibold text-slate-800">{s.application_deadline}</div>
                <div className="text-xs text-slate-500">
                  {s.days_remaining >= 0 ? `${s.days_remaining} days left` : `${Math.abs(s.days_remaining)} days ago`}
                </div>
              </div>
            </div>
            );
          })}
        </div>
      )}
    </div>
  );

  return (
    <Layout>
      <h1 className="text-2xl font-bold text-slate-900 mb-1">Deadline Tracker</h1>
      <p className="text-sm text-slate-500 mb-6">Stay ahead of closing scholarship windows with automated reminders.</p>
      {error ? (
        <div className="text-sm text-rose-600">{error}</div>
      ) : !data ? (
        <div className="text-sm text-slate-500">Loading deadlines...</div>
      ) : (
        <>
          <Section title="Closing Within 7 Days" items={data.closing_within_7_days} accent="text-rose-700" />
          <Section title="Closing Within 30 Days" items={data.closing_within_30_days} accent="text-amber-700" />
          <Section title="Upcoming Later" items={data.upcoming_later} accent="text-emerald-700" />
          <Section title="Expired" items={data.expired} accent="text-slate-500" />
        </>
      )}
    </Layout>
  );
}
