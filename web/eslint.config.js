import js from '@eslint/js';
import globals from 'globals';
import tsParser from '@typescript-eslint/parser';
import tsPlugin from '@typescript-eslint/eslint-plugin';
import reactPlugin from 'eslint-plugin-react';
import reactHooks from 'eslint-plugin-react-hooks';
import jsxA11y from 'eslint-plugin-jsx-a11y';

/**
 * NEXUS web — flat ESLint config.
 *
 * The repo previously had no ESLint config at all, so `npm run lint` failed
 * outright ("couldn't find an eslint.config.(js|mjs|cjs) file") and no rule was
 * ever enforced on the frontend.
 *
 * Two rules carry most of the value here:
 *   - react-hooks/rules-of-hooks  — an `Invalid hook call` crash took the whole
 *     chat surface down; this is the lint that catches it at author time.
 *   - jsx-a11y/alt-text + label-has-associated-control — the pages had 18
 *     `<label>` elements and zero `htmlFor`.
 */
export default [
  {
    ignores: [
      'dist/**',
      'node_modules/**',
      '../frontend/dist/**',
      'src/vite-env.d.ts',
    ],
  },

  js.configs.recommended,

  {
    files: ['**/*.{ts,tsx}'],
    languageOptions: {
      parser: tsParser,
      parserOptions: {
        ecmaVersion: 'latest',
        sourceType: 'module',
        ecmaFeatures: { jsx: true },
      },
      globals: {
        ...globals.browser,
        ...globals.es2021,
      },
    },
    plugins: {
      '@typescript-eslint': tsPlugin,
      react: reactPlugin,
      'react-hooks': reactHooks,
      'jsx-a11y': jsxA11y,
    },
    settings: {
      react: { version: 'detect' },
    },
    rules: {
      // ── Correctness: these are the ones that matter ──────────────────────
      'react-hooks/rules-of-hooks': 'error',

      // TypeScript already reports undefined symbols/vars far more accurately
      // than the core JS rules, which misread type-only positions.
      'no-undef': 'off',
      'no-unused-vars': 'off',
      '@typescript-eslint/no-unused-vars': [
        'warn',
        { argsIgnorePattern: '^_', varsIgnorePattern: '^_', caughtErrors: 'none' },
      ],

      // ── Accessibility (high signal only) ────────────────────────────────
      'jsx-a11y/alt-text': 'error',
      'jsx-a11y/anchor-is-valid': 'warn',
      'jsx-a11y/aria-props': 'error',
      'jsx-a11y/aria-role': 'error',
      'jsx-a11y/label-has-associated-control': 'warn',
      'jsx-a11y/no-noninteractive-element-interactions': 'warn',

      // ── React ───────────────────────────────────────────────────────────
      'react/jsx-uses-react': 'off',
      'react/react-in-jsx-scope': 'off',
      'react/prop-types': 'off',
      'react/display-name': 'off',
      'react/no-unescaped-entities': 'off',

      // Advisory only: the codebase has many intentional partial dep arrays,
      // and failing the build on them would block real work.
      'react-hooks/exhaustive-deps': 'warn',
    },
  },

  {
    // Config files and test utilities run in Node.
    files: ['*.config.{js,mjs,ts}', 'src/__tests__/**'],
    languageOptions: {
      globals: { ...globals.node },
    },
  },
];
