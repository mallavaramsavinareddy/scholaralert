import { useEffect, useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router-dom";
import api from "../api/client";
import { useAuth } from "../context/AuthContext";

export default function VerifyEmail() {
  const [searchParams] = useSearchParams();
  const location = useLocation();
  const { user, refreshUser } = useAuth();
  const [email, setEmail] = useState(location.state?.email || user?.email || "");
  const [otp, setOtp] = useState("");
  const [msg, setMsg] = useState(location.state?.message || "");
  const [err, setErr] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    const token = searchParams.get("token");
    if (token) {
      setLoading(true);
      api
        .post("/auth/verify-email", { token })
        .then((res) => {
          setMsg(res.data.message);
          refreshUser();
        })
        .catch((e) => setErr(e.response?.data?.detail || "Token verification failed."))
        .finally(() => setLoading(false));
    }
  }, [searchParams]);

  const verifyOtp = async (e) => {
    e.preventDefault();
    setErr("");
    setMsg("");
    setLoading(true);
    try {
      const { data } = await api.post("/auth/verify-email", { email, otp });
      setMsg(data.message);
      refreshUser();
    } catch (e2) {
      setErr(e2.response?.data?.detail || "Invalid OTP code.");
    } finally {
      setLoading(false);
    }
  };

  const resend = async () => {
    setErr("");
    try {
      const { data } = await api.post("/auth/resend-verification");
      setMsg(data.message);
    } catch (e2) {
      setErr(e2.response?.data?.detail || "Could not resend verification email.");
    }
  };

  return (
    <div className="min-h-screen bg-slate-50 flex items-center justify-center p-4">
      <div className="card max-w-md w-full p-8">
        <h1 className="text-xl font-semibold text-slate-900 mb-2">Verify your email</h1>
        <p className="text-sm text-slate-600 mb-4">
          Only verified email addresses receive automated scholarship notifications.
        </p>

        {msg && <div className="mb-4 rounded-lg bg-emerald-50 border border-emerald-200 px-3 py-2 text-sm text-emerald-700">{msg}</div>}
        {err && <div className="mb-4 rounded-lg bg-rose-50 border border-rose-200 px-3 py-2 text-sm text-rose-700">{err}</div>}

        <form onSubmit={verifyOtp} className="space-y-3">
          <input className="input-field" placeholder="Email address" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
          <input className="input-field tracking-widest text-center text-lg" placeholder="6-digit OTP" value={otp} onChange={(e) => setOtp(e.target.value)} required />
          <button type="submit" disabled={loading} className="btn-primary w-full">Verify OTP</button>
        </form>

        <div className="mt-4 flex items-center justify-between text-xs">
          {user && <button onClick={resend} className="text-brand-600 hover:underline">Resend code</button>}
          <Link to="/dashboard" className="text-slate-600 hover:underline ml-auto">Go to Dashboard</Link>
        </div>
      </div>
    </div>
  );
}
