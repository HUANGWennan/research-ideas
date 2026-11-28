"use strict";

(() => {
  if (!window.markdownit || !window.katex) return;

  const md = window.markdownit({ html: false, breaks: true });
  const escape = md.utils.escapeHtml;
  const delimiters = [
    ["$$", "$$", true],
    ["\\[", "\\]", true],
    ["\\(", "\\)", false],
    ["$", "$", false],
  ];

  function renderMath(expression, displayMode, original) {
    try {
      return window.katex.renderToString(expression, {
        output: "mathml",
        displayMode,
        trust: false,
        maxExpand: 250,
        maxSize: 20,
        strict: "ignore",
      });
    } catch (error) {
      if (!(error instanceof window.katex.ParseError)) throw error;
      if (original !== undefined) return escape(original);
      return '<code title="LaTeX 原式">' + escape(expression) + "</code>";
    }
  }

  function matchingEnd(text, close, start) {
    let index = text.indexOf(close, start);
    while (index !== -1) {
      let slashes = 0;
      while (text[index - slashes - 1] === "\\") slashes += 1;
      if (slashes % 2 === 0) return index;
      index = text.indexOf(close, index + close.length);
    }
    return -1;
  }

  md.inline.ruler.before("escape", "math_inline", (state, silent) => {
    const delimiter = delimiters.find(([open]) => state.src.startsWith(open, state.pos));
    if (!delimiter) return false;
    const [open, close, display] = delimiter;
    const start = state.pos + open.length;
    const end = matchingEnd(state.src, close, start);
    if (end === -1 || end + close.length > state.posMax) return false;
    const expression = state.src.slice(start, end);
    if (!expression.trim() || (!display && expression.includes("\n"))) return false;
    if (open === "$" && (/^\s|\s$/.test(expression) || /\d/.test(state.src[end + 1] || ""))) return false;
    if (!silent) {
      const token = state.push("math_inline", "", 0);
      token.content = expression.trim();
      token.meta = { display };
    }
    state.pos = end + close.length;
    return true;
  });

  md.block.ruler.before("fence", "math_block", (state, first, last, silent) => {
    if (state.sCount[first] - state.blkIndent >= 4) return false;
    const lineText = line => state.src.slice(state.bMarks[line] + state.tShift[line], state.eMarks[line]);
    const opening = lineText(first);
    const delimiter = delimiters.slice(0, 2).find(([open]) => opening.startsWith(open));
    if (!delimiter) return false;
    const [open, close] = delimiter;
    const lines = [];
    for (let line = first; line < last; line += 1) {
      if (line > first && state.sCount[line] < state.blkIndent && !state.isEmpty(line)) return false;
      const text = line === first ? opening.slice(open.length) : lineText(line);
      const end = matchingEnd(text, close, 0);
      if (end >= 0) {
        if (text.slice(end + close.length).trim()) return false;
        lines.push(text.slice(0, end));
        const expression = lines.join("\n").trim();
        if (!expression) return false;
        if (!silent) {
          const token = state.push("math_block", "", 0);
          token.content = expression;
          token.block = true;
          token.map = [first, line + 1];
          state.line = line + 1;
        }
        return true;
      }
      lines.push(text);
    }
    return false;
  }, { alt: ["paragraph", "reference", "blockquote", "list"] });

  const greek = "alpha|beta|gamma|delta|epsilon|varepsilon|zeta|eta|theta|vartheta|iota|kappa|lambda|mu|nu|xi|pi|rho|varrho|sigma|tau|upsilon|phi|varphi|chi|psi|omega|Gamma|Delta|Theta|Lambda|Xi|Pi|Sigma|Upsilon|Phi|Psi|Omega";
  const functions = "sin|cos|tan|log|ln|exp|lim|max|min|det";
  const commands = "frac|sqrt|partial|sum|prod|int|cdot|times|leq?|geq?|ne|approx";
  const namedSymbol = new RegExp("\\\\?\\b(" + greek + "|" + functions + ")\\b", "g");
  const operators = { "≤": "\\le ", "≥": "\\ge ", "≠": "\\ne ", "≈": "\\approx ", "∈": "\\in ",
    "≡": "\\equiv ", "−": "-", "×": "\\times ", "÷": "\\div ", "·": "\\cdot ", "∞": "\\infty ",
    "∑": "\\sum ", "∏": "\\prod ", "∫": "\\int ", "∂": "\\partial " };
  const word = "(?:\\\\(?:" + commands + ")|\\\\?(?:" + greek + "|" + functions
    + ")|[A-Z][A-Zabkmnrxy]|[A-Za-z])(?![A-Za-z])";
  const atom = word + String.raw`|[α-ωΑ-Ω∞∑∏∫∂]|\d+(?:\.\d+)?`;
  const mathLexeme = new RegExp(atom + String.raw`|[=<>≤≥≠≈∈≡+\-−*×·÷/()[\]{},_^′¹²³⁰⁴-⁹⁺⁻ᵀ₀-₉\x27]|\s`, "y");
  const mathStart = /[A-Za-zα-ωΑ-Ω∑∏∫∂\d([\\]/;
  const unsafeBoundary = /[A-Za-zα-ωΑ-Ω\d._/^\\$@?&#%=]/;
  const fractionTerm = String.raw`(?:\([^()]+\)|(?:\\[A-Za-z]+|[A-Za-zα-ωΑ-Ω]|\d+(?:\.\d+)?)(?:[_^](?:\{[^{}]+\}|[A-Za-z\d]))*(?:\s*\([^()]+\))?)`;
  const singleFraction = new RegExp(
    String.raw`(^|[=<>+\-])\s*(` + fractionTerm + String.raw`)\s*/\s*(` + fractionTerm
    + String.raw`)(?=\s*(?:$|[=<>+\-]))`, "g",
  );

  function rectangularMatrix(source) {
    const rows = [...source.matchAll(/\[([^[\]]+)\]/g)].map(row => row[1].split(","));
    if (rows.length < 2 || rows[0].length < 2 || rows.some(row => row.length !== rows[0].length)) return source;
    if (rows.some(row => row.some(cell => !cell.trim()))) return source;
    return "\\begin{pmatrix}" + rows.map(row => row.join("&")).join("\\\\") + "\\end{pmatrix}";
  }

  function latexForImplicit(source) {
    const withoutOuterParens = term => term.startsWith("(") ? term.slice(1, -1) : term.trim();
    return source
      .replace(namedSymbol, (_, symbol) => "\\" + symbol + " ")
      .replace(/([<>])=/g, (_, sign) => sign === "<" ? "\\le " : "\\ge ")
      .replace(/[≤≥≠≈∈≡−×÷·∞∑∏∫∂]/g, symbol => operators[symbol])
      .replace(/′/g, "'")
      .replace(/[¹²³⁰⁴-⁹⁺⁻ᵀ]+/g, script => "^{" + script.normalize("NFKC").replace(/−/g, "-") + "}")
      .replace(/[₀-₉]+/g, script => "_{" + script.normalize("NFKC") + "}")
      .replace(/([_^])\(([^()]+)\)/g, "$1{$2}")
      .replace(/([_^])([0-9]{2,}|[A-Za-z]\d+)(?![A-Za-z\d])/g, "$1{$2}")
      .replace(/\[\s*\[[^[\]]+\](?:\s*,\s*\[[^[\]]+\])+\s*\]/g, rectangularMatrix)
      .replace(singleFraction, (_, prefix, num, den) =>
        prefix + "\\frac{" + withoutOuterParens(num) + "}{" + withoutOuterParens(den) + "}");
  }

  function looksLikeFormula(source) {
    if (/[=<>≤≥≠≈∈≡+−\-*×·÷/,_^]$|^[=<>≤≥≠≈∈≡*,_^]/.test(source)) return false;
    const grouped = [];
    for (const c of source) {
      if ("([{".includes(c)) grouped.push(c);
      if (")]}".includes(c) && grouped.pop() !== "([{"[")]}".indexOf(c)]) return false;
    }
    if (grouped.length) return false;
    const relation = /[=<>≤≥≠≈∈≡]/.test(source);
    const scripted = /[A-Za-zα-ωΑ-Ω\d](?:[_^][{(A-Za-zα-ωΑ-Ω\d]|[′'¹²³⁰⁴-⁹ᵀ₀-₉])/.test(source);
    return scripted || /[∑∏∫∂]|\\(?:frac|sqrt|sum|prod|int)\b/.test(source)
      || (relation && (/[A-Za-zα-ωΑ-Ω]/.test(source) || /\d\s*[=<>≤≥≠≈+\-−×÷*/]\s*\d/.test(source)));
  }

  function renderImplicitText(text) {
    const output = [];
    let start = 0;
    for (let index = 0; index < text.length; index += 1) {
      if (!mathStart.test(text[index]) || unsafeBoundary.test(text[index - 1] || "")) continue;
      mathLexeme.lastIndex = index;
      let end = index;
      let depth = 0;
      while (end - index <= 300) {
        const match = mathLexeme.exec(text);
        if (!match || (depth === 0 && /[,\n)]/.test(match[0]))) break;
        if ("([{".includes(match[0])) depth += 1;
        if (")]}".includes(match[0])) depth -= 1;
        end = mathLexeme.lastIndex;
      }
      if (end === index) continue;
      const expression = text.slice(index, end).trimEnd();
      const boundary = text[index + expression.length] || "";
      if (expression.length <= 300 && !unsafeBoundary.test(boundary) && looksLikeFormula(expression)) {
        output.push(escape(text.slice(start, index)), renderMath(latexForImplicit(expression), false, expression));
        start = index + expression.length;
      }
      index = end - 1;
    }
    output.push(escape(text.slice(start)));
    return output.join("");
  }

  // Work on Markdown's text tokens so fenced code, inline code and links stay intact.
  md.core.ruler.after("text_join", "implicit_math", state => {
    for (const block of state.tokens) {
      let linkDepth = 0;
      for (const token of block.children || []) {
        if (token.type === "link_open") linkDepth += 1;
        if (token.type === "link_close") linkDepth -= 1;
        if (token.type === "text" && linkDepth === 0) token.type = "implicit_text";
      }
    }
  });
  md.renderer.rules.implicit_text = (tokens, index) => renderImplicitText(tokens[index].content);

  md.renderer.rules.math_inline = (tokens, index) => {
    const token = tokens[index];
    const content = renderMath(token.content, token.meta.display);
    return token.meta.display ? '<span class="math-display">' + content + "</span>" : content;
  };
  md.renderer.rules.math_block = (tokens, index) =>
    '<div class="math-display">' + renderMath(tokens[index].content, true) + "</div>\n";
  md.renderer.rules.image = (tokens, index) => escape(tokens[index].content);
  md.renderer.rules.table_open = () => '<div class="table-wrap"><table>\n';
  md.renderer.rules.table_close = () => "</table></div>\n";

  function renderFormula(line) {
    const tokens = md.parseInline(line, {});
    const containsMath = tokens[0]?.children.some(token => token.type === "math_inline");
    const expression = line.includes("\\") ? line : latexForImplicit(line);
    const content = containsMath ? md.renderer.render(tokens, md.options, {}) : renderMath(expression, true);
    return '<div class="formula">' + content + "</div>";
  }

  function renderFormulas(text) {
    const source = text.trim();
    if (/^\\begin\{/.test(source) && /\\end\{[^{}]+\}$/.test(source)) {
      return '<div class="formula">' + renderMath(source, true) + "</div>";
    }
    const lines = source.split("\n");
    const blocks = new Map(md.parse(source, {}).filter(token => token.type === "math_block")
      .map(token => [token.map[0], token]));
    const output = [];
    for (let index = 0; index < lines.length; index += 1) {
      const block = blocks.get(index);
      if (block) {
        output.push('<div class="formula">' + renderMath(block.content, true) + "</div>");
        index = block.map[1] - 1;
      } else if (lines[index].trim()) {
        output.push(renderFormula(lines[index].trim()));
      }
    }
    return output.join("");
  }

  for (const element of document.querySelectorAll("[data-markdown], [data-markdown-inline], [data-formulas]")) {
    const text = element.textContent;
    try {
      if (element.hasAttribute("data-formulas")) {
        element.innerHTML = renderFormulas(text);
      } else {
        element.innerHTML = element.hasAttribute("data-markdown") ? md.render(text) : md.renderInline(text);
      }
      element.classList.add("rendered-text");
    } catch (error) {
      console.warn("Research Ideas could not render a text block", error.name);
    }
  }
})();
