import { useState } from 'react';
import { Outlet, NavLink, useNavigate, useLocation } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  LayoutDashboard, Users, Activity, Cpu, Settings,
  LogOut, Info, ChevronLeft, ChevronRight, Menu, X,
  Sun, Moon, ShieldCheck, WifiOff, MessageSquare
} from 'lucide-react';
import { useAuth } from '../hooks/useAuth';
import { useTheme } from '../hooks/useTheme';
import { api } from '../services/api';

const baseNavItems = [
  { to: '/dashboard', icon: LayoutDashboard, label: 'Overview' },
  { to: '/patients', icon: Users, label: 'Patients' },
  { to: '/messages', icon: MessageSquare, label: 'Messages' },
  { to: '/devices', icon: Cpu, label: 'Devices' },
  { to: '/settings', icon: Settings, label: 'Settings' },
];

export default function AppLayout() {
  const { user, role, logout } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const navigate = useNavigate();
  const location = useLocation();

  const [isCollapsed, setIsCollapsed] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  // Periodic health ping for live backend status pill
  const { data: health, isSuccess: isBackendOnline } = useQuery({
    queryKey: ['system-health-pill'],
    queryFn: () => api.getHealth(),
    refetchInterval: 15_000,
  });

  // Periodic unread incoming SMS poll for Messages badge (admin only)
  const { data: unreadData } = useQuery({
    queryKey: ['unread-messages-count'],
    queryFn: () => api.getUnreadMessagesCount(),
    enabled: role === 'admin',
    refetchInterval: 10_000,
  });

  const unreadSmsCount = unreadData?.unread_count ?? 0;
  const navItems = baseNavItems.map((item) => ({
    ...item,
    badge:
      item.to === '/messages' && unreadSmsCount > 0
        ? `${unreadSmsCount}`
        : null,
  }));

  const handleLogout = () => {
    logout();
    navigate('/login');
  };

  const currentNav =
    navItems.find(item => location.pathname.startsWith(item.to)) ||
    (location.pathname.startsWith('/communication')
      ? navItems[2]
      : location.pathname.startsWith('/device-status') || location.pathname.startsWith('/system-status')
      ? navItems[3]
      : location.pathname.startsWith('/ecg') || location.pathname.startsWith('/recordings') || location.pathname.startsWith('/vitals') || location.pathname.startsWith('/prescriptions')
      ? navItems[1]
      : navItems[0]);

  return (
    <div className="flex h-screen bg-canvas text-clinical-text overflow-hidden font-sans select-none">
      {/* Mobile Backdrop */}
      {mobileMenuOpen && (
        <div
          className="fixed inset-0 bg-black/50 z-40 md:hidden transition-opacity"
          onClick={() => setMobileMenuOpen(false)}
        />
      )}

      {/* Sidebar (Desktop + Mobile Drawer) */}
      <aside
        className={`fixed md:static inset-y-0 left-0 z-50 flex flex-col transition-all duration-200 border-r border-clinical-border bg-recessed ${
          isCollapsed ? 'w-20' : 'w-64'
        } ${mobileMenuOpen ? 'translate-x-0' : '-translate-x-full md:translate-x-0'}`}
      >
        {/* Brand & Logo Header */}
        <div className="h-14 px-4 border-b border-clinical-border flex items-center justify-between flex-shrink-0">
          <div className="flex items-center gap-3 overflow-hidden">
            <div className="w-8 h-8 rounded-lg bg-surface border border-clinical-border flex items-center justify-center flex-shrink-0">
              <Activity className="w-4 h-4 text-clinical-accent" />
            </div>
            {!isCollapsed && (
              <div className="min-w-0">
                <div className="text-clinical-text font-semibold text-sm tracking-tight truncate">
                  HealthMonitor
                </div>
                <div className="text-clinical-muted text-[11px] truncate">
                  Rural Clinical Telemetry
                </div>
              </div>
            )}
          </div>

          {/* Desktop Collapse Toggle */}
          <button
            onClick={() => setIsCollapsed(!isCollapsed)}
            className="hidden md:flex items-center justify-center w-6 h-6 rounded-md hover:bg-surface text-clinical-muted hover:text-clinical-text transition-colors"
            title={isCollapsed ? 'Expand Sidebar' : 'Collapse Sidebar'}
          >
            {isCollapsed ? <ChevronRight className="w-4 h-4" /> : <ChevronLeft className="w-4 h-4" />}
          </button>

          {/* Mobile Close Button */}
          <button
            onClick={() => setMobileMenuOpen(false)}
            className="md:hidden text-clinical-muted hover:text-clinical-text"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Navigation Links */}
        <nav className="flex-1 p-3 space-y-1 overflow-y-auto">
          {navItems.map(({ to, icon: Icon, label, badge }) => (
            <NavLink
              key={to}
              to={to}
              onClick={() => setMobileMenuOpen(false)}
              className={({ isActive }) =>
                `group relative flex items-center gap-3 px-3 py-2 rounded-lg text-xs font-medium transition-colors duration-150 border ${
                  isActive
                    ? 'bg-surface border-clinical-border text-clinical-text font-semibold dark:bg-elevated dark:border-clinical-border-strong'
                    : 'border-transparent text-clinical-muted hover:text-clinical-text hover:bg-surface/60 dark:hover:bg-elevated/60'
                } ${isCollapsed ? 'justify-center' : ''}`
              }
              title={isCollapsed ? label : undefined}
            >
              {({ isActive }) => (
                <>
                  <Icon
                    className={`w-4 h-4 flex-shrink-0 ${
                      isActive ? 'text-clinical-accent' : 'text-clinical-muted group-hover:text-clinical-text'
                    }`}
                  />
                  {!isCollapsed && (
                    <span className="flex-1 truncate">{label}</span>
                  )}
                  {!isCollapsed && badge && (
                    <span className="tabular-nums text-[10px] font-mono font-semibold px-1.5 py-0.5 rounded-full bg-clinical-warning-bg text-clinical-warning border border-[var(--status-warn-border)]">
                      {badge} new
                    </span>
                  )}
                  {isCollapsed && (
                    <div className="absolute left-full ml-2 px-2.5 py-1 bg-surface border border-clinical-border text-clinical-text text-xs rounded-md pointer-events-none opacity-0 group-hover:opacity-100 transition-opacity z-50 whitespace-nowrap">
                      {label}{badge ? ` (${badge} new)` : ''}
                    </div>
                  )}
                </>
              )}
            </NavLink>
          ))}
        </nav>

        {/* User Identity & Logout Footer */}
        <div className="p-3 border-t border-clinical-border bg-recessed">
          <div className="flex items-center gap-2.5 px-2 py-1.5 mb-1.5">
            <div className="w-8 h-8 bg-surface border border-clinical-border rounded-full flex items-center justify-center text-clinical-text text-xs font-semibold flex-shrink-0">
              {user?.username?.[0]?.toUpperCase() ?? 'D'}
            </div>
            {!isCollapsed && (
              <div className="flex-1 min-w-0">
                <div className="text-clinical-text text-xs font-semibold truncate leading-tight">
                  {user?.full_name || user?.username}
                </div>
                <div className="text-clinical-muted text-[11px] truncate flex items-center gap-1 mt-0.5">
                  <ShieldCheck className="w-3 h-3 text-clinical-accent flex-shrink-0" />
                  {user?.is_admin ? 'Lead Clinician (Admin)' : 'Attending Physician'}
                </div>
              </div>
            )}
          </div>
          <button
            onClick={handleLogout}
            className={`flex items-center gap-2 w-full px-3 py-2 text-clinical-muted hover:text-clinical-critical hover:bg-clinical-critical-bg rounded-lg text-xs font-medium transition-colors ${
              isCollapsed ? 'justify-center' : ''
            }`}
            title="Sign out of Clinical Session"
          >
            <LogOut className="w-4 h-4 flex-shrink-0" />
            {!isCollapsed && <span>Sign out</span>}
          </button>
        </div>
      </aside>

      {/* Main View Area */}
      <div className="flex-1 flex flex-col min-w-0 overflow-hidden">
        {/* Top Navbar */}
        <header className="h-14 border-b border-clinical-border bg-surface px-4 md:px-6 flex items-center justify-between flex-shrink-0 z-30">
          {/* Left: Mobile hamburger + Breadcrumb */}
          <div className="flex items-center gap-3">
            <button
              onClick={() => setMobileMenuOpen(true)}
              className="md:hidden p-1.5 text-clinical-muted hover:text-clinical-text rounded-lg hover:bg-recessed"
            >
              <Menu className="w-5 h-5" />
            </button>
            <div className="flex items-center gap-2">
              <currentNav.icon className="w-4 h-4 text-clinical-accent hidden sm:block" />
              <span className="text-sm font-semibold text-clinical-text">{currentNav.label}</span>
              <span className="text-clinical-muted/50 text-xs hidden sm:inline">/</span>
              <span className="text-xs text-clinical-muted hidden sm:inline">Rural Telemetry Network</span>
            </div>
          </div>

          {/* Right: Telemetry Health + Theme Switcher + Doctor Chip */}
          <div className="flex items-center gap-2.5">
            {/* Live Backend Connection Indicator */}
            <div
              className={`flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium transition-colors ${
                isBackendOnline ? 'badge-green' : 'badge-red'
              }`}
              title={isBackendOnline ? `Cloud Backend Online: ${health?.status || 'Healthy'}` : 'Cloud Backend API unreachable'}
            >
              {isBackendOnline ? (
                <>
                  <span className="w-1.5 h-1.5 rounded-full bg-current flex-shrink-0" />
                  <span className="hidden sm:inline font-mono text-[11px] tabular-nums">Cloud API Online</span>
                </>
              ) : (
                <>
                  <WifiOff className="w-3 h-3" />
                  <span className="hidden sm:inline text-[11px]">API Offline</span>
                </>
              )}
            </div>

            {/* Dark / Light Theme Toggle */}
            <button
              onClick={toggleTheme}
              className="p-2 rounded-lg bg-surface hover:bg-recessed dark:bg-elevated dark:hover:bg-[#23272F] text-clinical-muted hover:text-clinical-text border border-clinical-border dark:border-clinical-border-strong transition-colors"
              title={`Switch to ${theme === 'dark' ? 'Swiss Clinical Light' : 'True Obsidian Dark'} Theme`}
              aria-label="Toggle theme"
            >
              {theme === 'dark' ? (
                <Sun className="w-4 h-4" />
              ) : (
                <Moon className="w-4 h-4" />
              )}
            </button>

            {/* Doctor Initials Avatar */}
            <div className="w-7 h-7 rounded-full bg-recessed border border-clinical-border flex items-center justify-center text-[11px] font-semibold text-clinical-text">
              {user?.username?.[0]?.toUpperCase() ?? 'D'}
            </div>
          </div>
        </header>

        {/* Subtle Neutral Research Disclaimer Bar */}
        <div className="bg-recessed border-b border-clinical-border px-4 md:px-6 py-1.5 flex items-center justify-between gap-2.5 flex-shrink-0">
          <div className="flex items-center gap-2 min-w-0">
            <Info className="w-3.5 h-3.5 text-clinical-muted flex-shrink-0" />
            <span className="text-clinical-muted text-[11px] truncate">
              <strong className="font-medium text-clinical-text">Clinical Research Prototype:</strong> Designed for low-power edge nodes (ESP32 DevKit V1 + SIM800L GPRS / SMS). Not intended for autonomous diagnostic decisions.
            </span>
          </div>
          <span className="hidden lg:inline text-[10px] text-clinical-muted font-mono tabular-nums flex-shrink-0">
            Node: ESP32-001 · Link: 2G GPRS + SMS
          </span>
        </div>

        {/* Dynamic Route Content */}
        <main className="flex-1 overflow-y-auto p-4 sm:p-6 bg-canvas">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
