import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

// Cutting the first ten characters off a time's text gives the day in that text's zone (`toISOString`: UTC), a day early for
// India until 05:30 IST (#444, #449, #495; #676). Date-only arithmetic may stay, with its reason on an eslint-disable line.
const CUT_DAY =
  "CallExpression[callee.property.name=/^(slice|substring|substr)$/][arguments.length=2][arguments.0.value=0][arguments.1.value=10]";

const eslintConfig = defineConfig([
  ...nextVitals,
  ...nextTs,
  {
    ignores: ["**/*.test.{ts,tsx}", "tests/**"],
    rules: {
      "no-restricted-syntax": [
        "error",
        {
          selector: CUT_DAY,
          message:
            "A day cut from a time's text is the wrong day near midnight. Use dateInZone (lib/format.ts) with the zone meant, or, for date-only arithmetic, disable this line with the reason.",
        },
      ],
    },
  },
  // Override default ignores of eslint-config-next.
  globalIgnores([
    // Default ignores of eslint-config-next:
    ".next/**",
    "out/**",
    "build/**",
    "next-env.d.ts",
  ]),
]);

export default eslintConfig;
