// ESLint settings: Next.js's recommended rules (React, hooks, accessibility,
// Next-specific mistakes) plus TypeScript's. Run with "npm run lint".
import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

export default defineConfig([
  ...nextVitals,
  ...nextTs,
  globalIgnores([".next/**", "node_modules/**", "next-env.d.ts", "test-results/**", "playwright-report/**", "e2e/.run/**"]),
  {
    rules: {
      // Three newer React rules (meant for code the React Compiler will
      // optimise) flag patterns the player and Watch Party rely on and that
      // were verified in browser tests: setting state inside effects when a
      // video changes, reading refs while rendering, a random tab id. They
      // stay as warnings (shown, not failing) until that code is reworked on
      // purpose; new code should avoid them.
      "react-hooks/set-state-in-effect": "warn",
      "react-hooks/refs": "warn",
      "react-hooks/purity": "warn",
      // A parameter named "_something" is unused on purpose (e.g. a callback
      // that ignores some of what it's given).
      "@typescript-eslint/no-unused-vars": ["warn", { argsIgnorePattern: "^_", varsIgnorePattern: "^_" }],
    },
  },
]);
