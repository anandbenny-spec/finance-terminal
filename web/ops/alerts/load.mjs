// Lets plain Node run the site's own TypeScript, so a phone message says what the bell says and the wording lives once:
// "@/…" and extensionless imports are resolved as the site's build does. Node strips the types itself.
import { existsSync, statSync } from "node:fs";
import { registerHooks } from "node:module";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const WEB = fileURLToPath(new URL("../../", import.meta.url));
const file = (base) => [base, `${base}.ts`, `${base}.tsx`, `${base}/index.ts`].find((f) => existsSync(f) && statSync(f).isFile());

registerHooks({
  resolve(specifier, context, next) {
    const own = context.parentURL?.startsWith("file:") && !context.parentURL.includes("/node_modules/");
    const base = specifier.startsWith("@/")
      ? path.join(WEB, specifier.slice(2))
      : own && specifier.startsWith(".")
        ? path.resolve(path.dirname(fileURLToPath(context.parentURL)), specifier)
        : null;
    const found = base && file(base);
    if (found) return { url: pathToFileURL(found).href, shortCircuit: true, ...(found.endsWith(".ts") && { format: "module-typescript" }) };
    return next(specifier === "next/cache" ? "next/cache.js" : specifier, context);
  },
});
