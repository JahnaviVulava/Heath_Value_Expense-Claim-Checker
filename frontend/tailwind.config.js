/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        navy: { 950: '#0b1f3a', 900: '#102a4c', 800: '#173b66' },
        brand: { 50: '#eff6ff', 100: '#dbeafe', 500: '#2878e3', 600: '#1767cf', 700: '#1555ad' },
      },
      boxShadow: { card: '0 8px 28px rgba(18, 42, 76, 0.06)' },
      fontFamily: { sans: ['Inter', 'ui-sans-serif', 'system-ui', 'sans-serif'] },
    },
  },
  plugins: [],
}
