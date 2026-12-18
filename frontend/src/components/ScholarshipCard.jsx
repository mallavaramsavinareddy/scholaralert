import { Link } from "react-router-dom";
import { Calendar, ExternalLink, FileText, Building2 } from "lucide-react";
import { EligibilityBadge, ProvenanceBadge } from "./Badges";
import { safeExternalUrl } from "../utils/url";

export default function ScholarshipCard({ scholarship }) {
  const s = scholarship;
  const portalUrl = safeExternalUrl(s.official_application_url || s.official_source_url);
  return (
    <div className="card p-5 flex flex-col h-full hover:border-brand-300 transition">
      <div className="flex flex-wrap items-start justify-between gap-2 mb-2">
        <div className="flex flex-wrap gap-1.5">
          <EligibilityBadge status={s.match_status} />
          <ProvenanceBadge status={s.verification_status} />
        </div>
        <span className="text-[11px] text-slate-500 font-mono">{s.retrieval_method}</span>
      </div>

      <h3 className="text-base font-semibold text-slate-900 mb-1">
        <Link to={`/scholarships/${s.id}`} className="hover:text-brand-600">
          {s.scholarship_name}
        </Link>
      </h3>
      <p className="text-xs text-slate-500 flex items-center gap-1.5 mb-3">
        <Building2 className="h-3.5 w-3.5" /> {s.provider || s.source_name || "Official Provider"}
      </p>

      {s.description && (
        <p className="text-sm text-slate-600 line-clamp-2 mb-3">{s.description}</p>
      )}

      <div className="text-xs text-slate-600 space-y-1 mb-4">
        <div className="flex items-center gap-1.5">
          <Calendar className="h-3.5 w-3.5 text-slate-400" />
          <span>
            Deadline:{" "}
            <strong className="text-slate-800">
              {s.application_deadline || "Not specified — verify officially"}
            </strong>
          </span>
        </div>
        {s.minimum_cgpa != null && <div>Minimum CGPA: <strong>{s.minimum_cgpa}</strong></div>}
        {s.maximum_family_income != null && (
          <div>Max family income: <strong>Rs. {Number(s.maximum_family_income).toLocaleString("en-IN")}</strong></div>
        )}
        {s.required_documents?.length > 0 && (
          <div className="flex items-start gap-1.5">
            <FileText className="h-3.5 w-3.5 text-slate-400 mt-0.5 shrink-0" />
            <span className="truncate">{s.required_documents.join(", ")}</span>
          </div>
        )}
      </div>

      <div className="mt-auto pt-3 border-t border-slate-100 flex items-center justify-between gap-2">
        <Link to={`/scholarships/${s.id}`} className="text-xs font-medium text-brand-600 hover:underline">
          View Details & Rules
        </Link>
        {portalUrl ? (
          <a
            href={portalUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 text-xs font-medium text-emerald-700 hover:underline"
          >
            Official Portal <ExternalLink className="h-3 w-3" />
          </a>
        ) : (
          <span className="text-xs text-slate-400">Invalid portal link</span>
        )}
      </div>
    </div>
  );
}
