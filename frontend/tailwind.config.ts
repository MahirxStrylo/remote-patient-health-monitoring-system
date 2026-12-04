import type { Config } from 'tailwindcss'

export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        canvas: 'var(--bg-canvas)',
        surface: 'var(--bg-surface)',
        recessed: 'var(--bg-recessed)',
        elevated: 'var(--bg-elevated)',
        clinical: {
          text: 'var(--text-primary)',
          muted: 'var(--text-muted)',
          border: 'var(--border-subtle)',
          'border-strong': 'var(--border-strong)',
          accent: 'var(--accent-text)',
          'accent-bg': 'var(--accent-bg)',
          'accent-soft': 'var(--accent-soft)',
          'accent-border': 'var(--accent-border)',
          ecg: 'var(--ecg-stroke)',
          success: 'var(--status-success-fg)',
          'success-bg': 'var(--status-success-bg)',
          warning: 'var(--status-warn-fg)',
          'warning-bg': 'var(--status-warn-bg)',
          critical: 'var(--status-crit-fg)',
          'critical-bg': 'var(--status-crit-bg)',
        },
      },
      fontFamily: {
        sans: ['Inter', '-apple-system', 'BlinkMacSystemFont', 'Segoe UI', 'Roboto', 'sans-serif'],
        mono: ['JetBrains Mono', 'Fira Code', 'Cascadia Code', 'monospace'],
      },
    },
  },
  plugins: [],
} satisfies Config
