import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { GraduationCap } from "lucide-react";
import { useAuth } from "../context/AuthContext";

export default function Register() {
  const { register } = useAuth();
  const navigate = useNavigate();
  const [form, setForm] = useState({
    full_name: "",
    email: "",
    password: "",
    state: "Telangana",
    district: "",
    consent_profile_storage: true,
    consent_email_notifications: true,
  });
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    setSubmitting(true);
    try {
      const data = await register(form);
      navigate("/verify-email", { state: { message: data.message, email: form.email } });
    } catch (err) {
      setError(err.response?.data?.detail || "Registration failed. Please check your inputs.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-50 flex items-center justify-center p-4">
      <div className="card max-w-md w-full p-8">
        <div className="flex items-center gap-2 font-bold text-brand-700 text-xl mb-1">
          <GraduationCap className="h-6 w-6 text-brand-600" /> ScholarAlert
        </div>
        <h1 className="text-xl font-semibold text-slate-900 mb-1">Create your student account</h1>
        <p className="text-xs text-slate-500 mb-6">
          We never ask for Aadhaar numbers, bank credentials, or portal passwords.
        </p>

        {error && (
          <div className="mb-4 rounded-lg bg-rose-50 border border-rose-200 px-3 py-2 text-sm text-rose-700">
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Full Name</label>
            <input
              required
              className="input-field"
              value={form.full_name}
              onChange={(e) => setForm({ ...form, full_name: e.target.value })}
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Email Address</label>
            <input
              required
              type="email"
              className="input-field"
              value={form.email}
              onChange={(e) => setForm({ ...form, email: e.target.value })}
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Password (min 8 chars)</label>
            <input
              required
              type="password"
              minLength={8}
              className="input-field"
              value={form.password}
              onChange={(e) => setForm({ ...form, password: e.target.value })}
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">State</label>
              <input
                className="input-field"
                value={form.state}
                onChange={(e) => setForm({ ...form, state: e.target.value })}
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">District</label>
              <input
                className="input-field"
                value={form.district}
                onChange={(e) => setForm({ ...form, district: e.target.value })}
              />
            </div>
          </div>

          <label className="flex items-start gap-2 text-xs text-slate-600">
            <input
              type="checkbox"
              required
              checked={form.consent_profile_storage}
              onChange={(e) => setForm({ ...form, consent_profile_storage: e.target.checked })}
              className="mt-0.5"
            />
            I consent to secure storage of my academic & eligibility profile for scholarship matching.
          </label>
          <label className="flex items-start gap-2 text-xs text-slate-600">
            <input
              type="checkbox"
              checked={form.consent_email_notifications}
              onChange={(e) => setForm({ ...form, consent_email_notifications: e.target.checked })}
              className="mt-0.5"
            />
            Send me personalized email notifications for matching scholarships and deadline changes.
          </label>

          <button type="submit" disabled={submitting} className="btn-primary w-full py-2.5">
            {submitting ? "Creating Account..." : "Register"}
          </button>
        </form>

        <p className="text-center text-xs text-slate-500 mt-5">
          Already have an account?{" "}
          <Link to="/login" className="text-brand-600 font-medium hover:underline">Sign In</Link>
        </p>
      </div>
    </div>
  );
}
