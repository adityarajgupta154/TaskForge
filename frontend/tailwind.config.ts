import type { Config } from "tailwindcss";

const config: Config = {
  darkMode: ["class"],
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        background: "var(--bg-canvas)",
        surface: "var(--bg-surface)",
        "surface-elevated": "var(--bg-elevated)",
        border: "var(--border-subtle)",
        foreground: "var(--text-primary)",
        muted: "var(--text-muted)",
        primary: "#6366F1",
        success: "#22C55E",
        warning: "#F59E0B",
        danger: "#EF4444",
        info: "#38BDF8"
      },
      fontFamily: {
        sans: ["var(--font-inter)", "system-ui", "sans-serif"],
        mono: ["var(--font-jetbrains-mono)", "monospace"]
      },
      borderRadius: {
        card: "12px",
        input: "8px"
      }
    }
  },
  plugins: [require("tailwindcss-animate")]
};

export default config;
