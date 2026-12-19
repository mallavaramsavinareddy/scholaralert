import { useEffect, useState } from "react";
import api from "../api/client";
import Layout from "../components/Layout";
import ScholarshipCard from "../components/ScholarshipCard";

export default function MatchedScholarships() {
  const [items, setItems] = useState([]);
  const [filter, setFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    setLoading(true);
    setError("");
    const url = filter ? `/scholarships/matched?status=${filter}` : "/scholarships/matched";
    api
      .get(url)
      .then((res) => setItems(res.data))
      .catch(() => setError("Could not load matched scholarships."))
      .finally(() => setLoading(false));
  }, [filter]);

  return (
    <Layout>
      <div className="flex flex-wrap items-center justify-between gap-3 mb-6">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Matched Scholarships</h1>
          <p className="text-sm text-slate-500">Deterministic eligibility evaluation against your profile.</p>
        </div>
        <select className="input-field w-52" value={filter} onChange={(e) => setFilter(e.target.value)}>
          <option value="">All Evaluated</option>
          <option value="ELIGIBLE">Eligible Only</option>
          <option value="POTENTIALLY_ELIGIBLE">Potentially Eligible</option>
          <option value="NOT_ELIGIBLE">Not Eligible</option>
        </select>
      </div>

      {loading ? (
        <div className="text-sm text-slate-500">Loading matched scholarships...</div>
      ) : error ? (
        <div className="text-sm text-rose-600">{error}</div>
      ) : items.length === 0 ? (
        <div className="card p-10 text-center text-sm text-slate-500">
          No matched scholarships found for this filter. Update your profile or wait for verified opportunities.
        </div>
      ) : (
        <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-5">
          {items.map((s) => <ScholarshipCard key={s.id} scholarship={s} />)}
        </div>
      )}
    </Layout>
  );
}
