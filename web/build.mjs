import { appendFile, cp, mkdir, readFile, rm } from "node:fs/promises";
import { build } from "esbuild";

const out = "dist";
await rm(out, { recursive: true, force: true });
await mkdir(out);
await build({
  entryPoints: { app: "src/app.ts", "map-worker": "node_modules/maplibre-gl/dist/maplibre-gl-worker.mjs" }, outdir: out, bundle: true, minify: true,
  format: "esm", target: "es2022", legalComments: "linked", sourcemap: false,
});
await Promise.all([cp("src/index.html", `${out}/index.html`), cp("src/style.css", `${out}/style.css`), cp("node_modules/maplibre-gl/dist/maplibre-gl.css", `${out}/maplibre-gl.css`), cp("../THIRD_PARTY_NOTICES.md", `${out}/notices.txt`),
  cp("public/data", `${out}/data`, { recursive: true, filter: (f) => !/(parity|proj)\.json$/.test(f) })]);
await appendFile(`${out}/notices.txt`, `\n\nMapLibre GL JS\n\n${await readFile("node_modules/maplibre-gl/LICENSE.txt", "utf-8")}`);
