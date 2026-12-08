"use strict";
const fs = require("node:fs");
const ts = require("./typescript/lib/typescript.js");

const PATH = /^(?:[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,63}\/){0,7}[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,63}\.ts$/;
const SAFE = (name) => name.length <= 200 && PATH.test(name) && !name.endsWith(".d.ts") &&
  !name.split("/").some(p => p.endsWith(".") || ["node_modules", "node-modules"].includes(p.toLowerCase()));
const options = {
  noEmit: true, strict: true, types: [], lib: ["lib.es2022.d.ts"],
  target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext,
  moduleResolution: ts.ModuleResolutionKind.Bundler, allowImportingTsExtensions: true,
  skipLibCheck: true, forceConsistentCasingInFileNames: true,
};

function references(input) {
  if (!input || Object.keys(input).sort().join() !== "anchor,files" || !Array.isArray(input.files) ||
      input.files.length < 1 || input.files.length > 8) throw Error("invalid");
  const files = new Map(), dirs = new Set(["/", "/selected", "/stdlib"]);
  const names = new Set();
  let bytes = 0;
  for (const row of input.files) {
    if (!row || Object.keys(row).sort().join() !== "path,text" || typeof row.path !== "string" ||
        !SAFE(row.path) || typeof row.text !== "string" || row.text.includes("\0") ||
        names.has(row.path.toLowerCase())) throw Error("invalid");
    names.add(row.path.toLowerCase());
    const size = Buffer.byteLength(row.text);
    bytes += size;
    if (size > 16384 || bytes > 49152) throw Error("invalid");
    const path = "/selected/" + row.path;
    files.set(path, row.text);
    let dir = path.slice(0, path.lastIndexOf("/"));
    while (!dirs.has(dir)) {
      dirs.add(dir);
      dir = dir.slice(0, dir.lastIndexOf("/"));
    }
  }
  const library = new Map();
  function read(name) {
    if (files.has(name)) return files.get(name);
    if (!/^\/stdlib\/lib\.(?:es5|es20(?:1[5-9]|2[0-2])(?:\.[a-z0-9.]+)?|decorators(?:\.legacy)?)\.d\.ts$/.test(name)) return undefined;
    if (!library.has(name)) {
      try {
        library.set(name, fs.readFileSync(__dirname + "/typescript/lib/" + name.slice(8), "utf8"));
      } catch (err) {
        if (err.code !== "ENOENT") throw err;
        library.set(name, undefined);
      }
    }
    return library.get(name);
  }
  const host = {
    fileExists: name => read(name) !== undefined, readFile: read,
    directoryExists: name => dirs.has(name), getDirectories: () => [],
    getSourceFile(name, version) {
      const data = read(name);
      return data === undefined ? undefined : ts.createSourceFile(name, data, version, true, ts.ScriptKind.TS);
    },
    getCurrentDirectory: () => "/selected",
    getDefaultLibLocation: () => "/stdlib",
    getDefaultLibFileName: () => "/stdlib/lib.es2022.d.ts",
    getCanonicalFileName: name => name, useCaseSensitiveFileNames: () => true,
    getNewLine: () => "\n", writeFile() { throw Error("unexpected emit"); },
  };
  const program = ts.createProgram([...files.keys()], options, host);
  const anchor = input.anchor;
  const none = status => ({status, references: [], truncated: false});
  if (!anchor || Object.keys(anchor).sort().join() !== "column_utf16,line,path" ||
      !files.has("/selected/" + anchor.path) || typeof anchor.path !== "string" ||
      ![anchor.line, anchor.column_utf16].every(n => Number.isInteger(n) && n >= 1 && n <= 16385)) throw Error("invalid");
  const sources = program.getSourceFiles().filter(sf => files.has(sf.fileName));
  if (sources.length !== files.size || sources.some(sf => program.getSyntacticDiagnostics(sf).length)) {
    return none("syntax_errors");
  }
  const selected = program.getSourceFile("/selected/" + anchor.path);
  const starts = selected.getLineStarts(), index = anchor.line - 1;
  if (index >= starts.length) return none("no_selected_symbol");
  const point = starts[index] + anchor.column_utf16 - 1;
  if (point >= (starts[index + 1] ?? selected.text.length)) return none("no_selected_symbol");

  const checker = program.getTypeChecker();
  function walk(root, visit) {
    const stack = [root];
    while (stack.length) {
      const node = stack.pop();
      if (ts.isIdentifier(node)) visit(node);
      ts.forEachChild(node, child => { stack.push(child); });
    }
  }
  let anchored;
  walk(selected, node => {
    if (node.getStart(selected) <= point && point < node.getEnd()) anchored = node;
  });
  if (!anchored) return none("no_selected_symbol");
  const original = checker.getSymbolAtLocation(anchored);
  const canonical = sym => sym && sym.flags & ts.SymbolFlags.Alias ? checker.getAliasedSymbol(sym) : sym;
  const symbol = canonical(original);
  if (!symbol?.declarations?.length ||
      !symbol.declarations.every(decl => files.has(decl.getSourceFile().fileName))) return none("no_selected_symbol");

  const rows = [], declarations = new Set(symbol.declarations.map(d => d.name));
  for (const sf of sources) {
    walk(sf, node => {
      const local = checker.getSymbolAtLocation(node);
      if (canonical(local) !== symbol) return;
      const start = node.getStart(sf), loc = sf.getLineAndCharacterOfPosition(start);
      rows.push({path: sf.fileName.slice(10), line: loc.line + 1, column_utf16: loc.character + 1,
                 length_utf16: node.getEnd() - start,
                 kind: declarations.has(node) ? "declaration" : local === symbol ? "reference" : "alias"});
    });
  }
  rows.sort((a, b) => (a.path < b.path ? -1 : a.path > b.path ? 1 : 0)
     || a.line - b.line || a.column_utf16 - b.column_utf16);
  return {status: "selected_symbol", references: rows.slice(0, 12), truncated: rows.length > 12};
}

const chunks = [];
let total = 0;
process.stdin.on("data", (chunk) => {
  total += chunk.length;
  if (total > 72 * 1024) process.exit(2);
  chunks.push(chunk);
});
process.stdin.on("end", () => {
  try {
    const input = JSON.parse(new TextDecoder("utf-8", {fatal: true}).decode(Buffer.concat(chunks)));
    process.stdout.write(JSON.stringify(references(input)) + "\n");
  } catch {
    process.exitCode = 2;
  }
});
