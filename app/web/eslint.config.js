import js from "@eslint/js";
import reactHooks from "eslint-plugin-react-hooks";
import globals from "globals";
import tseslint from "typescript-eslint";

// The browser does no financial maths (CLAUDE.md, docs/spec/frontend/state-and-data.md).
// Values arrive as Val with decimal-string `value`s. In pages and design components, arithmetic
// on a `.value`, numeric coercion of it, and Number/parseFloat/parseInt are refused; formatters
// in src/format/ (string-based rounding) and compareDecimal (ordering only) are the way out.
const ARITH = "/^[-+*\\/%]$|^\\*\\*$/";
const noValArithmetic = [
  "error",
  {
    selector: `BinaryExpression[operator=${ARITH}] > MemberExpression.left[property.name='value']`,
    message: "No arithmetic on Val values in the browser: use src/format/ or compute it in Python.",
  },
  {
    selector: `BinaryExpression[operator=${ARITH}] > MemberExpression.right[property.name='value']`,
    message: "No arithmetic on Val values in the browser: use src/format/ or compute it in Python.",
  },
  {
    selector: "AssignmentExpression[operator=/^[-+*\\/%]=$/] > MemberExpression[property.name='value']",
    message: "No arithmetic on Val values in the browser.",
  },
  {
    selector: "UnaryExpression[operator=/^[-+]$/] > MemberExpression[property.name='value']",
    message: "No numeric coercion of Val values: decimal strings stay strings.",
  },
  {
    selector: "CallExpression[callee.name=/^(Number|parseFloat|parseInt)$/]",
    message: "Do not turn decimal strings into numbers in pages or design: use src/format/.",
  },
];

export default tseslint.config(
  { ignores: ["dist", "node_modules"] },
  js.configs.recommended,
  ...tseslint.configs.strict,
  {
    files: ["src/**/*.{ts,tsx}", "lint-fixtures/**/*.{ts,tsx}"],
    languageOptions: { globals: globals.browser },
    plugins: { "react-hooks": reactHooks },
    rules: { ...reactHooks.configs.recommended.rules },
  },
  {
    files: ["src/pages/**/*.{ts,tsx}", "src/design/**/*.{ts,tsx}", "lint-fixtures/pages/**/*.{ts,tsx}"],
    rules: { "no-restricted-syntax": noValArithmetic },
  },
  {
    files: ["tests/**/*.mjs", "*.config.{js,ts}"],
    languageOptions: { globals: globals.node },
  },
);
