import { useEffect, useState } from "react";
import api from "../api/client";
import Layout from "../components/Layout";
import ScholarshipCard from "../components/ScholarshipCard";

export default function NewOpportunities() {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    api
      .get("/scholarships/new?days=30")
      .then((res) => setItems(res.data))
      .catch(() => setError("Could not load new opportunities."))
      .finally(() => setLoading(false));
  }, []);

  return (
    <Layout>
      <h1 className="text-2xl font-bold text-slate-900 mb-1">New Opportunities</h1>
      <p className="text-sm text-slate-500 mb-6">Recently published or imported scholarships (last 30 days).</p>
      {loading ? (
        <div className="text-sm text-slate-500">Loading...</div>
      ) : error ? (
        <div className="text-sm text-rose-600">{error}</div>
      ) : items.length === 0 ? (
        <div className="card p-10 text-center text-sm text-slate-500">No newly discovered opportunities in the last 30 days.</div>
      ) : (
        <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-5">
          {items.map((s) => <ScholarshipCard key={s.id} scholarship={s} />)}
        </div>
      )}
    </Layout>
  );
}
