/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        // Neutral (untinted) dark ramp: no blue cast in dark mode.
        ink: { 950: '#000000', 900: '#0a0a0a', 800: '#141414' },
        champagne: {
          100: '#f8f0df', 200: '#f3e4c3', 300: '#e8c98d', 400: '#d6ae63',
          500: '#bd914a', 600: '#9e7538', 700: '#7c5a2e',
        },
        // Legacy brand aliases retained for existing components.
        // Mapped onto the champagne ramp so every surface — light or dark —
        // speaks the single accent of the "Cinematic Obsidian Glass" system.
        brand: {
          50: '#fbf7ef',
          100: '#f8f0df',
          200: '#f3e4c3',
          300: '#e8c98d',
          400: '#d6ae63',
          500: '#bd914a', // Primary brand accent
          600: '#9e7538', // Hover / active
          700: '#7c5a2e',
          800: '#5f441f',
          900: '#432f14',
          950: '#2b1c0d',
        },
        // Semantic surfaces for Light Mode (default) and Dark Mode
        canvas: {
          light: '#f6f5f2',
          dark: '#000000',
        },
        surface: {
          light: '#ffffff',
          'light-muted': '#f1f5f9', // slate-100
          'light-border': '#e2e8f0', // slate-200
          dark: '#0a0a0a',
          'dark-muted': '#171717',
          'dark-border': '#262626',
        },
      },
      fontFamily: {
        sans: ['"Plus Jakarta Sans"', 'Inter', '-apple-system', 'BlinkMacSystemFont', '"Segoe UI"', 'Roboto', 'sans-serif'],
        display: ['"Plus Jakarta Sans"', 'sans-serif'],
        body: ['Inter', 'sans-serif'],
        // Editorial display serif reserved for the MovieLoad wordmark.
        brand: ['"Playfair Display"', 'Georgia', 'Cambria', 'serif'],
      },
      boxShadow: {
        'subtle': '0 1px 3px 0 rgba(0, 0, 0, 0.05), 0 1px 2px -1px rgba(0, 0, 0, 0.05)',
        'card': '0 4px 6px -1px rgba(0, 0, 0, 0.05), 0 2px 4px -2px rgba(0, 0, 0, 0.05)',
        'card-hover': '0 10px 15px -3px rgba(0, 0, 0, 0.08), 0 4px 6px -4px rgba(0, 0, 0, 0.04)',
        'orange-glow': '0 0 15px rgba(189, 145, 74, 0.28)',
        'champagne': '0 0 22px rgba(189, 145, 74, 0.28)',
        'modal': '0 20px 25px -5px rgba(0, 0, 0, 0.15), 0 8px 10px -6px rgba(0, 0, 0, 0.1)',
      }
    },
  },
  plugins: [],
}
