import { useEffect, useState } from "react";
import { useParams, Link } from "react-router-dom";
import { ArrowLeft, ExternalLink, CheckCircle2, XCircle, HelpCircle } from "lucide-react";
import api from "../api/client";
import Layout from "../components/Layout";
import { EligibilityBadge, ProvenanceBadge } from "../components/Badges";
import { safeExternalUrl } from "../utils/url";

export default function ScholarshipDetail() {
  const { id } = useParams();
  const [data, setData] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api
      .get(`/scholarships/${id}`)
      .then((res) => setData(res.data))
      .catch(() => setError("Scholarship not found."));
  }, [id]);

  if (error) return <Layout><div className="text-sm text-rose-600">{error}</div></Layout>;
  if (!data) return <Layout><div className="text-sm text-slate-500">Loading...</div></Layout>;

  const { scholarship: s, change_history } = data;
  const applicationUrl = safeExternalUrl(s.official_application_url || s.official_source_url);
  const sourceUrl = safeExternalUrl(s.official_source_url);
  const guidelinesUrl = safeExternalUrl(s.other_eligibility_conditions?.official_guidelines_pdf);
  const faqUrl = safeExternalUrl(s.other_eligibility_conditions?.official_faq_pdf);
  const epassGuidelineUrls = Array.isArray(s.other_eligibility_conditions?.official_guideline_pdfs)
    ? s.other_eligibility_conditions.official_guideline_pdfs.map((u) => safeExternalUrl(u)).filter(Boolean)
    : [];
  const iconFor = (status) => {
    if (status === "PASSED") return <CheckCircle2 className="h-4 w-4 text-emerald-600" />;
    if (status === "FAILED") return <XCircle className="h-4 w-4 text-rose-600" />;
    return <HelpCircle className="h-4 w-4 text-amber-600" />;
  };

  return (
    <Layout>
      <Link to="/matched" className="inline-flex items-center gap-1 text-xs text-slate-600 hover:text-brand-600 mb-4">
        <ArrowLeft className="h-3.5 w-3.5" /> Back to Matched Scholarships
      </Link>

      <div className="card p-6 mb-6">
        <div className="flex flex-wrap items-center gap-2 mb-3">
          <EligibilityBadge status={s.match_status} />
          <ProvenanceBadge status={s.verification_status} />
          <span className="text-xs font-mono bg-slate-100 text-slate-600 px-2 py-0.5 rounded">{s.retrieval_method}</span>
        </div>
        <h1 className="text-2xl font-bold text-slate-900 mb-1">{s.scholarship_name}</h1>
        <p className="text-sm text-slate-500 mb-4">{s.provider || s.source_name}</p>
        {s.description && <p className="text-sm text-slate-700 mb-5 whitespace-pre-line">{s.description}</p>}

        <div className="grid sm:grid-cols-3 gap-4 text-sm bg-slate-50 rounded-lg p-4 mb-5">
          <div><div className="text-xs text-slate-500">Start Date</div><strong>{s.application_start_date || "Not specified"}</strong></div>
          <div><div className="text-xs text-slate-500">Deadline</div><strong>{s.application_deadline || "Not specified"}</strong></div>
          <div><div className="text-xs text-slate-500">Last Verified</div><strong>{s.last_verified_at ? new Date(s.last_verified_at).toLocaleString() : "Pending"}</strong></div>
        </div>

        {s.required_documents?.length > 0 && (
          <div className="mb-5">
            <h2 className="text-sm font-semibold text-slate-900 mb-2">Required Documents</h2>
            <ul className="list-disc pl-5 text-sm text-slate-700 space-y-1">
              {s.required_documents.map((d) => <li key={d}>{d}</li>)}
            </ul>
          </div>
        )}

        <div className="flex flex-wrap gap-3">
          {applicationUrl && (
            <a href={applicationUrl} target="_blank" rel="noopener noreferrer" className="btn-primary">
              Open Official Application Page <ExternalLink className="h-4 w-4" />
            </a>
          )}
          {sourceUrl && (
            <a href={sourceUrl} target="_blank" rel="noopener noreferrer" className="btn-secondary">
              View Official Source URL
            </a>
          )}
          {guidelinesUrl && (
            <a href={guidelinesUrl} target="_blank" rel="noopener noreferrer" className="btn-secondary">
              Official Guidelines PDF <ExternalLink className="h-4 w-4" />
            </a>
          )}
          {faqUrl && (
            <a href={faqUrl} target="_blank" rel="noopener noreferrer" className="btn-secondary">
              Official FAQ PDF <ExternalLink className="h-4 w-4" />
            </a>
          )}
          {epassGuidelineUrls.map((pdfUrl, idx) => (
            <a key={pdfUrl} href={pdfUrl} target="_blank" rel="noopener noreferrer" className="btn-secondary">
              Guideline PDF {idx + 1} <ExternalLink className="h-4 w-4" />
            </a>
          ))}
          {!applicationUrl && !sourceUrl && (
            <span className="text-xs text-rose-600">No safe external URL available.</span>
          )}
        </div>
      </div>

      <div className="grid lg:grid-cols-2 gap-6">
        <div className="card p-6">
          <h2 className="text-base font-semibold text-slate-900 mb-3">Condition-by-Condition Eligibility</h2>
          {!s.rule_evaluations?.length ? (
            <p className="text-sm text-slate-500">No evaluated rules yet.</p>
          ) : (
            <div className="space-y-3">
              {s.rule_evaluations.map((e, i) => (
                <div key={i} className="flex items-start gap-3 p-3 rounded-lg border border-slate-100 bg-slate-50/70">
                  <div className="mt-0.5">{iconFor(e.status)}</div>
                  <div className="text-sm">
                    <div className="font-medium text-slate-900">{e.label} — <span className="text-xs font-semibold">{e.status}</span></div>
                    <div className="text-xs text-slate-600">{e.reason}</div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="card p-6">
          <h2 className="text-base font-semibold text-slate-900 mb-3">Change Detection History</h2>
          {change_history.length === 0 ? (
            <p className="text-sm text-slate-500">No changes recorded.</p>
          ) : (
            <div className="space-y-3">
              {change_history.map((c) => (
                <div key={c.id} className="p-3 rounded-lg border border-slate-100 text-xs">
                  <div className="font-semibold text-brand-700">{c.change_type} ({c.field_name})</div>
                  <div className="text-slate-600 mt-1">Old: <span className="font-mono">{JSON.stringify(c.old_value)}</span></div>
                  <div className="text-emerald-700">New: <span className="font-mono">{JSON.stringify(c.new_value)}</span></div>
                  <div className="text-slate-400 mt-1">{new Date(c.detected_at).toLocaleString()}</div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </Layout>
  );
}
