/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    "./src/**/*.{html,ts}",
  ],
  theme: {
    extend: {
      colors: {
        background: '#0B0F19',
        surface: '#1A2235',
        primary: '#3B82F6',
        secondary: '#8B5CF6',
        accent: '#10B981',
        textPrimary: '#F3F4F6',
        textSecondary: '#9CA3AF',
        border: '#374151'
      }
    },
  },
  plugins: [],
}
