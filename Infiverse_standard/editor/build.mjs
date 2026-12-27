// Bundles the editor source into a single classic script at
// ../src/ui/vendor/codemirror.bundle.js.  Run `npm ci && npm run build`.
import { build } from "esbuild";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const out = resolve(here, "..", "src", "ui", "vendor", "codemirror.bundle.js");
const result = await build({
  entryPoints: [resolve(here, "src", "entry.js")],
  bundle: true,
  format: "iife",
  minify: true,
  target: ["es2020"],
  legalComments: "none",
  outfile: out,
  metafile: true,
});
console.log("wrote", out, "bytes:", Object.values(result.metafile.outputs)[0].bytes);
