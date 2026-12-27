// Infiverse workbench editor adapter.  CodeMirror 6 is bundled into
// src/ui/vendor/codemirror.bundle.js by `npm run build`; nothing is fetched at
// runtime.  The bundle exposes one global, `window.InfiverseEditor`, because
// the workbench UI is a classic (non-module) script.
import { EditorState, Compartment } from "@codemirror/state";
import {
  EditorView,
  keymap,
  lineNumbers,
  highlightActiveLine,
  highlightActiveLineGutter,
  drawSelection,
  dropCursor,
  rectangularSelection,
  crosshairCursor,
} from "@codemirror/view";
import {
  defaultKeymap,
  history,
  historyKeymap,
  indentWithTab,
} from "@codemirror/commands";
import {
  StreamLanguage,
  syntaxHighlighting,
  HighlightStyle,
  bracketMatching,
  indentOnInput,
  foldGutter,
} from "@codemirror/language";
import { closeBrackets, closeBracketsKeymap } from "@codemirror/autocomplete";
import { searchKeymap, highlightSelectionMatches } from "@codemirror/search";
import { tags } from "@lezer/highlight";

// Keyword list mirrors src/lexer/lexer.c and docs/SYNTAX.md closely enough for
// colouring; it is presentation only and never drives parsing.
const KEYWORDS = new Set([
  "using", "window", "show", "hide", "at", "layer", "new", "block", "thread",
  "task", "endless", "daemon", "restart", "single", "on", "start", "if", "elif",
  "else", "while", "for", "in", "unless", "repeat", "until", "till", "do",
  "break", "and", "or", "not", "wait", "yield", "stop", "all", "say", "print",
  "cursor", "int", "float", "str", "bool", "array", "true", "false", "include",
  "delete", "this", "func", "fn", "return", "import", "as", "main", "global",
  "pause", "resume", "kill", "join", "lock", "unlock", "send", "recv", "stage",
  "background", "sprite", "goto", "move", "box", "costume", "face", "turn",
  "point_to", "velocity", "gravity", "bounce", "size", "sound", "music", "text",
  "broadcast", "clone", "declare", "case", "record", "recorded", "with", "const",
  "autosave", "quit_on_escape", "fullscreen", "fixed", "ghost", "clickable",
  "drag", "secret", "tag", "forever", "when", "be", "type", "min", "max", "try",
  "final", "finally", "catch", "match", "throw",
]);
const BUILTINS = new Set([
  "len", "push", "pop", "range", "str", "int", "float", "bool", "abs", "sin",
  "cos", "tan", "sqrt", "floor", "ceil", "round", "random", "time", "input",
]);

// Imit language streaming tokenizer: comments, strings, numbers, keywords,
// function names and operators.
const imLanguage = StreamLanguage.define({
  token(stream) {
    if (stream.eatSpace()) return null;
    if (stream.match("#")) {
      stream.skipToEnd();
      return "comment";
    }
    if (stream.match(/^"(?:[^"\\]|\\.)*"?/) || stream.match(/^'(?:[^'\\]|\\.)*'?/)) {
      return "string";
    }
    if (stream.match(/^\d+(?:\.\d+)?(?:[A-Za-z]+)?/)) return "number";
    if (stream.match(/^[A-Za-z_][\w]*/)) {
      const word = stream.current();
      if (KEYWORDS.has(word)) return "keyword";
      if (BUILTINS.has(word)) return "builtin";
      if (stream.peek() === "(") return "def";
      return "variable";
    }
    if (stream.match(/^(?:==|!=|<=|>=|->|\.\.|&&|\|\||[+\-*/%<>=!&|^~?:])/)) return "operator";
    if (stream.match(/^[()[\]{},.;]/)) return "punctuation";
    stream.next();
    return null;
  },
  languageData: {
    commentTokens: { line: "#" },
    indentOnInput: /^\s*[{}]\s*$/,
  },
});

const imHighlight = HighlightStyle.define([
  { tag: tags.comment, color: "var(--cm-comment)", fontStyle: "italic" },
  { tag: tags.string, color: "var(--cm-string)" },
  { tag: tags.number, color: "var(--cm-number)" },
  { tag: tags.keyword, color: "var(--cm-keyword)", fontWeight: "600" },
  { tag: tags.bool, color: "var(--cm-keyword)" },
  { tag: tags.standard(tags.variableName), color: "var(--cm-builtin)" },
  { tag: tags.function(tags.variableName), color: "var(--cm-function)" },
  { tag: tags.definition(tags.variableName), color: "var(--cm-function)" },
  { tag: tags.variableName, color: "var(--cm-variable)" },
  { tag: tags.operator, color: "var(--cm-operator)" },
  { tag: tags.punctuation, color: "var(--cm-punctuation)" },
]);

const theme = EditorView.theme(
  {
    "&": {
      height: "100%",
      minHeight: "360px",
      fontSize: "13px",
      color: "var(--fg)",
      backgroundColor: "var(--code-bg)",
      border: "1px solid var(--border)",
      borderRadius: "6px",
    },
    "&.cm-focused": { outline: "1px solid var(--accent)" },
    ".cm-scroller": {
      fontFamily: "ui-monospace, Consolas, 'Cascadia Mono', monospace",
      lineHeight: "1.6",
      overflow: "auto",
    },
    ".cm-content": { padding: "10px 0", caretColor: "var(--fg)" },
    ".cm-gutters": {
      backgroundColor: "var(--code-bg)",
      color: "var(--muted)",
      border: "none",
      paddingRight: "6px",
    },
    ".cm-activeLine": { backgroundColor: "rgba(128, 128, 128, 0.12)" },
    ".cm-activeLineGutter": { backgroundColor: "transparent", color: "var(--fg)" },
    ".cm-selectionBackground, &.cm-focused .cm-selectionBackground, ::selection": {
      backgroundColor: "rgba(80, 140, 220, 0.30)",
    },
    ".cm-matchingBracket": {
      backgroundColor: "rgba(80, 140, 220, 0.25)",
      outline: "1px solid var(--accent)",
    },
    ".cm-search": {
      backgroundColor: "var(--panel)",
      color: "var(--fg)",
      border: "1px solid var(--border)",
      borderRadius: "6px",
      padding: "6px 8px",
    },
    ".cm-search input, .cm-search button": {
      color: "var(--fg)",
      backgroundColor: "var(--bg)",
      border: "1px solid var(--border)",
      borderRadius: "4px",
      margin: "2px",
    },
    ".cm-panels": { backgroundColor: "var(--panel)", color: "var(--fg)" },
  },
  { dark: false },
);

/**
 * Create a CodeMirror editor in `host`.
 * options: { doc, readOnly, onDocChange(text), onSave(), onFind(), onCursor(line, col) }
 * Returns an adapter: getValue, setValue, focus, selectLine, setReadOnly, setDoc,
 * destroy, isCodeMirror.
 */
function create(host, options = {}) {
  const opts = options || {};
  const readOnlyComp = new Compartment();
  const state = EditorState.create({
    doc: opts.doc || "",
    extensions: [
      lineNumbers(),
      highlightActiveLineGutter(),
      highlightActiveLine(),
      drawSelection(),
      dropCursor(),
      rectangularSelection(),
      crosshairCursor(),
      history(),
      indentOnInput(),
      bracketMatching(),
      closeBrackets(),
      foldGutter(),
      highlightSelectionMatches(),
      syntaxHighlighting(imHighlight),
      imLanguage,
      theme,
      readOnlyComp.of(EditorState.readOnly.of(!!opts.readOnly)),
      keymap.of([
        {
          key: "Mod-s",
          preventDefault: true,
          run() {
            if (typeof opts.onSave === "function") opts.onSave();
            return true;
          },
        },
        {
          key: "Mod-f",
          run() {
            if (typeof opts.onFind === "function") {
              opts.onFind();
              return true;
            }
            return false;
          },
        },
        indentWithTab,
        ...closeBracketsKeymap,
        ...defaultKeymap,
        ...searchKeymap,
        ...historyKeymap,
      ]),
      EditorView.updateListener.of((update) => {
        if (update.docChanged && typeof opts.onDocChange === "function") {
          opts.onDocChange(update.state.doc.toString());
        }
        if ((update.selectionSet || update.docChanged) && typeof opts.onCursor === "function") {
          const head = update.state.selection.main.head;
          const line = update.state.doc.lineAt(head);
          opts.onCursor(line.number, head - line.from + 1);
        }
      }),
    ],
  });
  const view = new EditorView({ state, parent: host });
  host.cmView = view;
  return {
    isCodeMirror: true,
    getValue: () => view.state.doc.toString(),
    setValue(text) {
      const current = view.state.doc.toString();
      if (current === text) return;
      view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: text } });
    },
    setDoc: (text) => view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: text } }),
    focus: () => view.focus(),
    setReadOnly(value) {
      view.dispatch({ effects: readOnlyComp.reconfigure(EditorState.readOnly.of(!!value)) });
    },
    selectLine(lineNumber) {
      const clamp = Math.max(1, Math.min(lineNumber, view.state.doc.lines));
      const line = view.state.doc.line(clamp);
      view.dispatch({ selection: { anchor: line.from, head: line.to }, scrollIntoView: true });
      view.focus();
    },
    selectRange(from, to) {
      const len = view.state.doc.length;
      const a = Math.max(0, Math.min(from, len));
      const b = Math.max(a, Math.min(to, len));
      view.dispatch({ selection: { anchor: a, head: b }, scrollIntoView: true });
    },
    getSelection() {
      const s = view.state.selection.main;
      return { from: s.from, to: s.to };
    },
    getCursorLine() {
      const head = view.state.selection.main.head;
      return view.state.doc.lineAt(head).number;
    },
    replaceAll(query, replacement) {
      if (!query) return 0;
      const src = view.state.doc.toString();
      const next = src.split(query).join(replacement);
      if (next === src) return 0;
      view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: next } });
      return src.split(query).length - 1;
    },
    findNext(query, from) {
      if (!query) return -1;
      const src = view.state.doc.toString();
      const start = Math.max(0, Math.min(from || 0, src.length));
      let i = src.indexOf(query, start);
      if (i < 0) i = src.indexOf(query);
      if (i >= 0) {
        view.dispatch({ selection: { anchor: i, head: i + query.length }, scrollIntoView: true });
        view.focus();
      }
      return i;
    },
    destroy: () => view.destroy(),
  };
}

window.InfiverseEditor = { create, version: "cm6" };
