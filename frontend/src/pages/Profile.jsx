import { useEffect, useState } from "react";
import api from "../api/client";
import Layout from "../components/Layout";

export default function Profile() {
  const [form, setForm] = useState({
    full_name: "",
    state: "",
    district: "",
    education_level: "",
    course: "",
    branch: "",
    academic_year: "",
    college_university: "",
    cgpa_or_percentage: "",
    score_type: "CGPA",
    previous_academic_performance: "",
    annual_family_income: "",
    domicile_state: "",
    category: "",
    gender: "",
  });
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    api
      .get("/profile")
      .then(({ data }) => {
        setForm({
          full_name: data.full_name || "",
          state: data.state || "",
          district: data.district || "",
          education_level: data.education_level || "",
          course: data.course || "",
          branch: data.branch || "",
          academic_year: data.academic_year || "",
          college_university: data.college_university || "",
          cgpa_or_percentage: data.cgpa_or_percentage ?? "",
          score_type: data.score_type || "CGPA",
          previous_academic_performance: data.previous_academic_performance || "",
          annual_family_income: data.annual_family_income ?? "",
          domicile_state: data.domicile_state || "",
          category: data.category || "",
          gender: data.gender || "",
        });
      })
      .catch((error) => {
        setErr(error.response?.data?.detail || "Could not load student profile.");
      });
  }, []);

  const handleSave = async (e) => {
    e.preventDefault();
    setMsg("");
    setErr("");
    setSaving(true);
    try {
      const payload = {
        ...form,
        cgpa_or_percentage: form.cgpa_or_percentage === "" ? null : Number(form.cgpa_or_percentage),
        annual_family_income: form.annual_family_income === "" ? null : Number(form.annual_family_income),
      };
      await api.put("/profile", payload);
      setMsg("Profile saved securely and scholarship matches recalculated.");
    } catch (error) {
      setErr(error.response?.data?.detail || "Failed to update profile.");
    } finally {
      setSaving(false);
    }
  };

  const field = (label, key, type = "text", placeholder = "") => (
    <div>
      <label className="block text-xs font-medium text-slate-700 mb-1">{label}</label>
      <input
        type={type}
        step={type === "number" ? "any" : undefined}
        placeholder={placeholder}
        className="input-field"
        value={form[key]}
        onChange={(e) => setForm({ ...form, [key]: e.target.value })}
      />
    </div>
  );

  return (
    <Layout>
      <h1 className="text-2xl font-bold text-slate-900 mb-1">My Student Profile</h1>
      <p className="text-sm text-slate-500 mb-6">
        Annual family income is encrypted at rest. We never collect Aadhaar numbers or bank credentials.
      </p>

      {msg && <div className="mb-4 rounded-lg bg-emerald-50 border border-emerald-200 px-4 py-2 text-sm text-emerald-700">{msg}</div>}
      {err && <div className="mb-4 rounded-lg bg-rose-50 border border-rose-200 px-4 py-2 text-sm text-rose-700">{err}</div>}

      <form onSubmit={handleSave} className="card p-6 space-y-6">
        <div>
          <h2 className="text-sm font-semibold text-slate-900 mb-3">Personal Information</h2>
          <div className="grid sm:grid-cols-3 gap-4">
            {field("Full Name", "full_name")}
            {field("State", "state", "text", "Telangana")}
            {field("District", "district", "text", "Hyderabad")}
          </div>
        </div>

        <div>
          <h2 className="text-sm font-semibold text-slate-900 mb-3">Academic Information</h2>
          <div className="grid sm:grid-cols-3 gap-4">
            {field("Education Level", "education_level", "text", "Undergraduate / Postgraduate")}
            {field("Course", "course", "text", "B.Tech")}
            {field("Branch", "branch", "text", "CSE")}
            {field("Academic Year", "academic_year", "text", "3rd Year")}
            {field("College / University", "college_university")}
            <div className="grid grid-cols-2 gap-2">
              {field("Score", "cgpa_or_percentage", "number", "8.5")}
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Scale</label>
                <select className="input-field" value={form.score_type} onChange={(e) => setForm({ ...form, score_type: e.target.value })}>
                  <option value="CGPA">CGPA</option>
                  <option value="PERCENTAGE">Percentage</option>
                </select>
              </div>
            </div>
            {field("Previous Academic Performance", "previous_academic_performance", "text", "e.g., 12th: 94%")}
          </div>
        </div>

        <div>
          <h2 className="text-sm font-semibold text-slate-900 mb-3">Eligibility Information</h2>
          <div className="grid sm:grid-cols-4 gap-4">
            {field("Annual Family Income (INR)", "annual_family_income", "number", "200000")}
            {field("Domicile State", "domicile_state", "text", "Telangana")}
            {field("Category (if relevant)", "category", "text", "General / OBC / SC / ST / EWS")}
            {field("Gender (optional)", "gender", "text", "Female / Male / Other")}
          </div>
        </div>

        <button type="submit" disabled={saving} className="btn-primary">
          {saving ? "Saving & Re-matching..." : "Save Profile"}
        </button>
      </form>
    </Layout>
  );
}
