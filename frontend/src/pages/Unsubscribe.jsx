import { useEffect, useState } from "react";
import { useSearchParams, Link } from "react-router-dom";
import api from "../api/client";

export default function Unsubscribe() {
  const [params] = useSearchParams();
  const [msg, setMsg] = useState("Processing unsubscribe request...");

  useEffect(() => {
    const token = params.get("token");
    if (!token) {
      setMsg("Missing unsubscribe token.");
      return;
    }
    api
      .post(`/auth/unsubscribe?token=${encodeURIComponent(token)}`)
      .then((res) => setMsg(res.data.message))
      .catch((err) => setMsg(err.response?.data?.detail || "Invalid unsubscribe link."));
  }, [params]);

  return (
    <div className="min-h-screen bg-slate-50 flex items-center justify-center p-4">
      <div className="card max-w-md w-full p-8 text-center">
        <h1 className="text-xl font-bold text-slate-900 mb-2">Email Preferences</h1>
        <p className="text-sm text-slate-600 mb-6">{msg}</p>
        <Link to="/" className="btn-primary">Return Home</Link>
      </div>
    </div>
  );
}
