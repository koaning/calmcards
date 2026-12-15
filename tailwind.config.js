/** @type {import('tailwindcss').Config} */
module.exports = {
  darkMode: 'class',
  content: [
    './templates/**/*.html',
    './src/**/*.py',
    './static/js/**/*.js',
    './docs/resources/**/*.md',
    './scripts/build_site.py',
  ],
  safelist: [
    // Dynamic icon sizes in templates/partials/icons.html (`'h-' ~ size ~ ' w-' ~ size`).
    'h-3', 'w-3', 'h-4', 'w-4', 'h-5', 'w-5', 'h-6', 'w-6',
    // Common utilities for user-authored HTML cards (see docs/resources/custom-html.md).
    {
      pattern: /^(bg|text|border)-(gray|zinc|neutral|red|orange|amber|yellow|green|emerald|sky|blue|indigo|purple|pink)-(50|100|200|500|600|700|800|900)$/,
      variants: ['dark'],
    },
    'border', 'border-2', 'border-l-2', 'border-l-4', 'border-t', 'border-b',
    'rounded', 'rounded-sm', 'rounded-md', 'rounded-lg', 'rounded-xl', 'rounded-full',
    'p-1', 'p-2', 'p-3', 'p-4', 'p-5', 'p-6',
    'px-2', 'px-3', 'px-4', 'py-1', 'py-2', 'py-3',
    'm-2', 'my-2', 'my-4', 'mt-2', 'mt-4', 'mb-2', 'mb-4', 'mx-auto',
    'gap-2', 'gap-3', 'gap-4', 'space-y-1', 'space-y-2', 'space-y-3',
    'flex', 'inline-flex', 'grid', 'grid-cols-2', 'grid-cols-3',
    'items-center', 'justify-between', 'justify-center',
    'block', 'inline-block', 'hidden', 'w-full', 'max-w-sm', 'max-w-md', 'max-w-lg',
    'text-xs', 'text-sm', 'text-base', 'text-lg', 'text-xl', 'text-2xl',
    'font-normal', 'font-medium', 'font-semibold', 'font-bold', 'italic', 'underline',
    'text-left', 'text-center', 'text-right',
    'shadow', 'shadow-sm', 'shadow-md',
  ],
  theme: {
    extend: {
      fontFamily: {
        sans: ['Calibre', 'Inter', 'system-ui', 'sans-serif'],
        mono: ['"JetBrains Mono"', 'monospace'],
        serif: ['Merriweather', 'serif'],
      },
      colors: {
        primary: {
          50: '#f0f9ff',
          100: '#e0f2fe',
          200: '#bae6fd',
          300: '#7dd3fc',
          400: '#38bdf8',
          500: '#0ea5e9',
          600: '#0284c7',
          700: '#0369a1',
          800: '#075985',
          900: '#0c4a6e',
          950: '#082f49',
        },
      },
    },
  },
  plugins: [],
};
