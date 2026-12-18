import { Link } from "react-router-dom";
import { BellRing, CalendarCheck, GraduationCap, ShieldCheck, ArrowRight, FileSearch } from "lucide-react";

export default function Landing() {
  const features = [
    {
      icon: FileSearch,
      title: "Authorized Source Monitoring",
      desc: "Modular adapters track official APIs, permitted public announcements, RSS feeds, and verified PDF circulars.",
    },
    {
      icon: ShieldCheck,
      title: "Deterministic Eligibility Engine",
      desc: "Transparent PASS / FAIL / NEEDS VERIFICATION checks — no fabricated criteria or hidden black-box rules.",
    },
    {
      icon: CalendarCheck,
      title: "Change & Deadline Detection",
      desc: "Detects deadline extensions, reopened portals, and eligibility updates automatically with full history.",
    },
    {
      icon: BellRing,
      title: "Proactive Brevo Alerts",
      desc: "Receive personalized email alerts when verified opportunities match your profile. Never asks for portal passwords.",
    },
  ];

  return (
    <div className="min-h-screen bg-white">
      <header className="border-b border-slate-200">
        <div className="max-w-6xl mx-auto px-6 h-16 flex items-center justify-between">
          <div className="flex items-center gap-2 font-bold text-brand-700 text-xl">
            <GraduationCap className="h-7 w-7 text-brand-600" />
            <span>ScholarAlert</span>
          </div>
          <div className="flex items-center gap-3">
            <Link to="/login" className="btn-secondary">Sign In</Link>
            <Link to="/register" className="btn-primary">Create Profile</Link>
          </div>
        </div>
      </header>

      <section className="bg-gradient-to-b from-brand-50/70 to-white py-20 px-6">
        <div className="max-w-4xl mx-auto text-center">
          <span className="inline-block rounded-full bg-emerald-50 border border-emerald-200 text-emerald-700 px-3 py-1 text-xs font-semibold mb-4">
            Proactive Scholarship Opportunity Intelligence
          </span>
          <h1 className="text-4xl sm:text-5xl font-extrabold text-slate-900 tracking-tight mb-5">
            Don't search for scholarships. <br />
            <span className="text-brand-600">Let scholarships find you.</span>
          </h1>
          <p className="text-lg text-slate-600 max-w-2xl mx-auto mb-8">
            Register once with your academic and eligibility profile. ScholarAlert monitors authorized official sources, detects new opportunities and deadline extensions, and alerts you directly.
          </p>
          <div className="flex flex-wrap justify-center gap-3">
            <Link to="/register" className="btn-primary px-6 py-3 text-base">
              Get Started Free <ArrowRight className="h-4 w-4" />
            </Link>
            <Link to="/login" className="btn-secondary px-6 py-3 text-base">
              Student / Admin Login
            </Link>
          </div>
        </div>
      </section>

      <section className="max-w-6xl mx-auto px-6 py-16">
        <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-6">
          {features.map(({ icon: Icon, title, desc }) => (
            <div key={title} className="card p-6">
              <div className="h-10 w-10 rounded-lg bg-brand-50 text-brand-600 flex items-center justify-center mb-4">
                <Icon className="h-5 w-5" />
              </div>
              <h3 className="font-semibold text-slate-900 mb-2">{title}</h3>
              <p className="text-sm text-slate-600">{desc}</p>
            </div>
          ))}
        </div>
      </section>

      <footer className="border-t border-slate-200 py-8 px-6 text-center text-xs text-slate-500">
        ScholarAlert never collects Aadhaar numbers, bank credentials, or external scholarship portal passwords.
      </footer>
    </div>
  );
}
