# Vendored workbench editor

`codemirror.bundle.js` is an offline, self-contained CodeMirror 6 bundle used by
`Infiverse_standard/src/ui/app.js`.  It exposes one global, `window.InfiverseEditor`
(`create(host, options)`), and loads no CDN or network resources.

- Editor core: CodeMirror 6 (`@codemirror/view`, `state`, `commands`, `language`,
  `search`, `autocomplete`) + Lezer highlighting (`@lezer/highlight`). MIT.
- Language support: a small stream tokenizer for `.im` in
  `Infiverse_standard/editor/src/entry.js` (comments `#`, strings, numbers,
  keywords from `src/lexer/lexer.c`, function calls). No Lezer grammar needed.
- Rebuild: `cd Infiverse_standard/editor && npm ci && npm run build`
  (writes this directory's `codemirror.bundle.js`).
- Licenses: see `THIRD_PARTY_LICENSES.md`.
