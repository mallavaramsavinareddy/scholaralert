import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Bot, Send, Sparkles, ExternalLink, AlertCircle, Loader2 } from "lucide-react";
import api from "../api/client";
import Layout from "../components/Layout";
import { EligibilityBadge } from "../components/Badges";
import { safeExternalUrl } from "../utils/url";

const SUGGESTED_QUESTIONS = [
  "Which scholarships are suitable for me?",
  "Why am I eligible or ineligible?",
  "What documents are required?",
  "What are the important deadlines?",
  "Explain my best matching scholarship in simple language.",
];

export default function AIAssistant() {
  const [question, setQuestion] = useState("");
  const [scholarshipId, setScholarshipId] = useState("");
  const [scholarships, setScholarships] = useState([]);
  const [aiStatus, setAiStatus] = useState(null);
  const [messages, setMessages] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    api.get("/ai/status").then((res) => setAiStatus(res.data)).catch(() => setAiStatus(null));
    api.get("/scholarships").then((res) => setScholarships(res.data || [])).catch(() => setScholarships([]));
  }, []);

  const askQuestion = async (rawText) => {
    const text = (rawText ?? question).trim();
    if (text.length < 2 || loading) return;

    setError("");
    setQuestion("");
    setLoading(true);
    setMessages((prev) => [...prev, { role: "user", text }]);

    try {
      const payload = { question: text };
      if (scholarshipId) payload.scholarship_id = scholarshipId;
      const { data } = await api.post("/ai/ask", payload);
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          text: data.answer,
          model: data.model,
          grounded: data.grounded_scholarships || [],
          summary: data.match_summary || null,
          disclaimer: data.disclaimer,
        },
      ]);
    } catch (err) {
      const detail = err.response?.data?.detail || "Could not reach the AI Scholarship Assistant. Please try again.";
      setError(detail);
    } finally {
      setLoading(false);
    }
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    askQuestion(question);
  };

  return (
    <Layout>
      <div className="flex flex-wrap items-start justify-between gap-3 mb-5">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 flex items-center gap-2">
            <Bot className="h-6 w-6 text-brand-600" /> AI Scholarship Assistant
          </h1>
          <p className="text-sm text-slate-500">
            Powered by Google Gemini and grounded strictly in ScholarAlert&apos;s verified scholarship database.
          </p>
        </div>
        {aiStatus && (
          <span
            className={`text-xs rounded-full border px-2.5 py-1 font-medium ${
              aiStatus.configured
                ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                : "bg-amber-50 text-amber-700 border-amber-200"
            }`}
          >
            {aiStatus.configured ? `Gemini Ready (${aiStatus.model})` : "Gemini Not Configured"}
          </span>
        )}
      </div>

      <div className="card p-4 sm:p-5 mb-5">
        <div className="flex flex-col sm:flex-row sm:items-center gap-3 mb-3">
          <label htmlFor="ai-scholarship-select" className="text-xs font-medium text-slate-700 shrink-0">
            Focus on scholarship (optional):
          </label>
          <select
            id="ai-scholarship-select"
            className="input-field sm:max-w-md text-sm"
            value={scholarshipId}
            onChange={(e) => setScholarshipId(e.target.value)}
            disabled={loading}
          >
            <option value="">All verified scholarships in my dashboard</option>
            {scholarships.map((s) => (
              <option key={s.id} value={s.id}>
                {s.scholarship_name}
              </option>
            ))}
          </select>
        </div>

        <div className="flex flex-wrap gap-2">
          {SUGGESTED_QUESTIONS.map((q) => (
            <button
              key={q}
              type="button"
              disabled={loading}
              onClick={() => askQuestion(q)}
              className="inline-flex items-center gap-1 rounded-full bg-slate-100 hover:bg-brand-50 hover:text-brand-700 text-slate-700 px-3 py-1.5 text-xs font-medium transition disabled:opacity-50"
            >
              <Sparkles className="h-3 w-3" /> {q}
            </button>
          ))}
        </div>
      </div>

      {error && (
        <div className="mb-4 rounded-lg bg-rose-50 border border-rose-200 px-4 py-3 text-sm text-rose-700 flex items-start gap-2">
          <AlertCircle className="h-4 w-4 mt-0.5 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      <div className="card flex flex-col min-h-[340px] max-h-[60vh]">
        <div className="flex-1 overflow-y-auto p-4 sm:p-6 space-y-4">
          {messages.length === 0 && !loading && (
            <div className="text-center text-sm text-slate-500 py-10">
              Ask a question about your matching scholarships, eligibility reasons, required documents, or upcoming deadlines.
            </div>
          )}

          {messages.map((m, idx) =>
            m.role === "user" ? (
              <div key={idx} className="flex justify-end">
                <div className="bg-brand-600 text-white rounded-2xl rounded-tr-sm px-4 py-2.5 text-sm max-w-[85%] sm:max-w-[70%]">
                  {m.text}
                </div>
              </div>
            ) : (
              <div key={idx} className="flex justify-start">
                <div className="bg-slate-50 border border-slate-200 rounded-2xl rounded-tl-sm px-4 py-3 text-sm text-slate-800 max-w-[95%] sm:max-w-[85%] space-y-3">
                  <div className="whitespace-pre-line leading-relaxed">{m.text}</div>

                  {m.summary && (
                    <div className="flex flex-wrap gap-2 text-[11px] text-slate-600 pt-2 border-t border-slate-200">
                      <span>Records checked: <strong>{m.summary.total_records_considered}</strong></span>
                      <span>• Eligible: <strong>{m.summary.eligible}</strong></span>
                      <span>• Potentially eligible: <strong>{m.summary.potentially_eligible}</strong></span>
                      <span>• Not eligible: <strong>{m.summary.not_eligible}</strong></span>
                    </div>
                  )}

                  {m.grounded?.length > 0 && (
                    <div className="pt-2 border-t border-slate-200 space-y-1.5">
                      <div className="text-[11px] font-semibold text-slate-600 uppercase tracking-wide">
                        Database Records Referenced
                      </div>
                      <div className="space-y-1">
                        {m.grounded.slice(0, 6).map((g) => {
                          const url = safeExternalUrl(g.official_application_url);
                          return (
                            <div key={g.id} className="flex flex-wrap items-center justify-between gap-2 text-xs bg-white border border-slate-100 rounded-lg px-2.5 py-1.5">
                              <div className="flex flex-wrap items-center gap-2 min-w-0">
                                <Link to={`/scholarships/${g.id}`} className="font-medium text-brand-700 hover:underline truncate">
                                  {g.scholarship_name}
                                </Link>
                                <EligibilityBadge status={g.match_status} />
                              </div>
                              <div className="flex items-center gap-2 shrink-0 text-[11px] text-slate-500">
                                {g.application_deadline && <span>Due: {g.application_deadline}</span>}
                                {url && (
                                  <a
                                    href={url}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="inline-flex items-center gap-0.5 text-emerald-700 hover:underline"
                                  >
                                    Portal <ExternalLink className="h-3 w-3" />
                                  </a>
                                )}
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  {m.disclaimer && (
                    <div className="text-[11px] text-slate-400">
                      {m.disclaimer} {m.model ? `(${m.model})` : ""}
                    </div>
                  )}
                </div>
              </div>
            )
          )}

          {loading && (
            <div className="flex items-center gap-2 text-sm text-slate-500">
              <Loader2 className="h-4 w-4 animate-spin text-brand-600" />
              Analyzing your profile and verified scholarships with Gemini...
            </div>
          )}
        </div>

        <form onSubmit={handleSubmit} className="p-3 sm:p-4 border-t border-slate-200 flex gap-2">
          <input
            type="text"
            className="input-field flex-1"
            placeholder="Ask about eligibility, documents, deadlines, or a specific scholarship..."
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            maxLength={1000}
            disabled={loading}
          />
          <button
            type="submit"
            disabled={loading || question.trim().length < 2}
            className="btn-primary shrink-0 disabled:opacity-50"
          >
            <Send className="h-4 w-4" />
            <span className="hidden sm:inline">Ask</span>
          </button>
        </form>
      </div>
    </Layout>
  );
}
