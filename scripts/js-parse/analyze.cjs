"use strict";

// Trusted parser. Input is text only: never create a Program/CompilerHost,
// ask Node to import input, run diagnostics that resolve files, or evaluate it.
const ts = require("./typescript/lib/typescript.js");
const KINDS = Object.freeze({js: ts.ScriptKind.JS, jsx: ts.ScriptKind.JSX,
  ts: ts.ScriptKind.TS, tsx: ts.ScriptKind.TSX});
const LIMIT = 72 * 1024;
const SOURCE_LIMIT = 48 * 1024;
const MAX_ITEMS = 32;
const MAX_BYTES = 4096;

function analyze(raw) {
  const input = JSON.parse(new TextDecoder("utf-8", {fatal: true}).decode(raw));
  if (!input || Array.isArray(input) || Object.keys(input).length !== 2
      || typeof input.kind !== "string" || !Object.hasOwn(KINDS, input.kind) || typeof input.source !== "string"
      || Buffer.byteLength(input.source) > SOURCE_LIMIT || input.source.includes("\0")
      || /[\uD800-\uDFFF]/u.test(input.source)) {
    return {status: "invalid_input"};
  }
  const file = ts.createSourceFile("fixture." + input.kind, input.source, ts.ScriptTarget.Latest,
    false, KINDS[input.kind]);
  if (file.parseDiagnostics.length > 0) return {status: "syntax_error"};
  const report = {status: "ok", declarations: [], imports: [], truncated: false};
  function item(group, kind, text, location) {
    if (report.declarations.length + report.imports.length >= MAX_ITEMS) {
      report.truncated = true;
      return false;
    }
    if (Buffer.byteLength(text) > 160) {
      report.truncated = true;
      return true;
    }
    const pos = file.getLineAndCharacterOfPosition(location.getStart(file));
    report[group].push({kind, text, line: pos.line + 1, column_utf16: pos.character + 1});
    if (Buffer.byteLength(JSON.stringify(report)) > MAX_BYTES - 24) {
      report[group].pop();
      report.truncated = true;
      return false;
    }
    return true;
  }

  outer: for (const node of file.statements) {
    let kind, moduleRef;
    if (ts.isImportDeclaration(node)) {
      kind = "import";
      moduleRef = node.moduleSpecifier;
    } else if (ts.isExportDeclaration(node)) {
      kind = "reexport";
      moduleRef = node.moduleSpecifier;
    } else if (ts.isImportEqualsDeclaration(node) && ts.isExternalModuleReference(node.moduleReference)) {
      kind = "import_equals";
      moduleRef = node.moduleReference.expression;
    }
    if (moduleRef && ts.isStringLiteral(moduleRef)
        && !item("imports", kind, moduleRef.text, moduleRef)) break;

    if (ts.isVariableStatement(node)) {
      for (const declaration of node.declarationList.declarations) {
        if (ts.isIdentifier(declaration.name)
            && !item("declarations", "variable", declaration.name.text, declaration.name)) break outer;
      }
      continue;
    }
    const declarationKind = ts.isClassDeclaration(node) ? "class"
      : ts.isFunctionDeclaration(node) ? "function"
      : ts.isInterfaceDeclaration(node) ? "interface"
      : ts.isTypeAliasDeclaration(node) ? "type"
      : ts.isEnumDeclaration(node) ? "enum" : null;
    if (declarationKind && node.name && ts.isIdentifier(node.name)
        && !item("declarations", declarationKind, node.name.text, node.name)) break;
  }
  return report;
}

(async () => {
  if (process.env.XENTECK_PARSE_ISOLATION === "1") {
    const interfaces = Object.entries(require("node:os").networkInterfaces());
    if (process.getuid() !== 65534 || !process.permission
        || process.permission.has("fs.write", "/opt/parser")
        || interfaces.some(([name, family]) => name !== "lo" || family.some(item => !item.internal))) {
      console.log(JSON.stringify({status: "isolation_error"}));
      return;
    }
  }
  const chunks = [];
  let size = 0;
  try {
    for await (const data of process.stdin) {
      size += data.length;
      if (size > LIMIT) {
        console.log(JSON.stringify({status: "input_too_large"}));
        return;
      }
      chunks.push(data);
    }
    console.log(JSON.stringify(analyze(Buffer.concat(chunks, size))));
  } catch (error) {
    console.log(JSON.stringify({status: error instanceof SyntaxError || error instanceof TypeError
      ? "invalid_input" : error instanceof RangeError ? "parse_limit" : "parser_error"}));
  }
})();
