import { Link, useLocation, useNavigate } from "react-router-dom";
import {
  Bell,
  Bot,
  CalendarClock,
  GraduationCap,
  LayoutDashboard,
  LogOut,
  Settings,
  ShieldCheck,
  Sparkles,
  User,
  CheckCircle2,
  Menu,
  X,
} from "lucide-react";
import { useState } from "react";
import { useAuth } from "../context/AuthContext";

export default function Layout({ children }) {
  const { user, logout } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);

  const navItems = [
    { to: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
    { to: "/profile", label: "My Profile", icon: User },
    { to: "/matched", label: "Matched Scholarships", icon: CheckCircle2 },
    { to: "/new-opportunities", label: "New Opportunities", icon: Sparkles },
    { to: "/deadlines", label: "Deadline Tracker", icon: CalendarClock },
    { to: "/ai-assistant", label: "AI Assistant", icon: Bot },
    { to: "/notifications", label: "Notification History", icon: Bell },
    { to: "/settings", label: "Settings", icon: Settings },
  ];
  if (user?.is_admin) {
    navItems.push({ to: "/admin", label: "Admin Console", icon: ShieldCheck });
  }

  const handleLogout = () => {
    logout();
    navigate("/");
  };

  return (
    <div className="min-h-screen flex bg-slate-50">
      {/* Sidebar */}
      <aside
        className={`fixed inset-y-0 left-0 z-40 w-64 bg-white border-r border-slate-200 transform transition-transform lg:translate-x-0 lg:static ${
          open ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        <div className="h-16 px-5 flex items-center justify-between border-b border-slate-200">
          <Link to="/dashboard" className="flex items-center gap-2 text-brand-700 font-bold text-lg">
            <GraduationCap className="h-6 w-6 text-brand-600" />
            <span>ScholarAlert</span>
          </Link>
          <button className="lg:hidden text-slate-500" onClick={() => setOpen(false)}>
            <X className="h-5 w-5" />
          </button>
        </div>

        <nav className="p-3 space-y-1">
          {navItems.map(({ to, label, icon: Icon }) => {
            const active = location.pathname === to;
            return (
              <Link
                key={to}
                to={to}
                onClick={() => setOpen(false)}
                className={`flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition ${
                  active
                    ? "bg-brand-50 text-brand-700"
                    : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
                }`}
              >
                <Icon className="h-4 w-4" />
                {label}
              </Link>
            );
          })}
        </nav>

        <div className="mt-auto p-4 border-t border-slate-200 absolute bottom-0 left-0 right-0 bg-white">
          <div className="text-xs text-slate-500 truncate mb-2">{user?.email}</div>
          {!user?.is_email_verified && (
            <Link
              to="/verify-email"
              className="block text-xs font-medium text-amber-700 bg-amber-50 border border-amber-200 rounded-md px-2.5 py-1.5 mb-2"
            >
              Verify email to enable alerts
            </Link>
          )}
          <button onClick={handleLogout} className="btn-secondary w-full text-xs">
            <LogOut className="h-3.5 w-3.5" /> Sign Out
          </button>
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex-1 flex flex-col min-w-0">
        <header className="h-16 bg-white border-b border-slate-200 px-4 lg:px-8 flex items-center justify-between sticky top-0 z-30">
          <button className="lg:hidden text-slate-600" onClick={() => setOpen(true)}>
            <Menu className="h-6 w-6" />
          </button>
          <p className="text-xs sm:text-sm text-slate-500">
            Don't search for scholarships. Let scholarships find you.
          </p>
          <div className="flex items-center gap-2">
            {user?.is_email_verified ? (
              <span className="text-xs bg-emerald-50 text-emerald-700 border border-emerald-200 rounded-full px-2.5 py-1 font-medium">
                Verified Email
              </span>
            ) : (
              <Link to="/verify-email" className="text-xs bg-amber-50 text-amber-700 border border-amber-200 rounded-full px-2.5 py-1 font-medium">
                Unverified
              </Link>
            )}
          </div>
        </header>
        <main className="p-4 lg:p-8 flex-1 max-w-7xl w-full mx-auto">{children}</main>
      </div>
    </div>
  );
}
