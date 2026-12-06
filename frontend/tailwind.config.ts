import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      fontFamily: {
        sans: ["var(--font-inter)", "ui-sans-serif", "system-ui", "sans-serif"],
        mono: ["var(--font-mono)", "ui-monospace", "SFMono-Regular", "monospace"],
      },
      colors: {
        studio: {
          bg: "#07090f",
          panel: "#0f1320",
          card: "#151a2c",
          border: "rgba(255, 255, 255, 0.09)",
        },
      },
      boxShadow: {
        glow: "0 0 36px -8px rgba(139, 92, 246, 0.45)",
      },
    },
  },
  plugins: [],
};

export default config;
