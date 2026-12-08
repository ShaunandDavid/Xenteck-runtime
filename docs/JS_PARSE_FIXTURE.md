# JS/TS syntax qualification fixture

This qualification runs independently of the optional [operator syntax command](CODING.md#inspect-one-javascript-or-typescript-file). The parser is not a broker tool or a required runtime dependency. It runs eight committed synthetic cases through a separately built, digest-pinned Node image. The build downloads the official [TypeScript 5.9.3 release](https://github.com/microsoft/TypeScript/releases/tag/v5.9.3) package and verifies its pinned SHA-512 before extraction. No npm lifecycle, project configuration or project dependency is loaded. The package's [Apache-2.0 license](https://github.com/microsoft/TypeScript/blob/v5.9.3/LICENSE.txt) and notices remain in the isolated build context and image. No compiler files are vendored in this repository.

The fixed worker uses the [Compiler API](https://github.com/microsoft/TypeScript/wiki/Using-the-Compiler-API) to create a syntax tree from stdin, not a compiler program, filesystem host, plugin or language service. It inventories top-level named variables, functions, classes, interfaces, aliases and enums, plus literal static imports and re-exports, including TypeScript's import-equals form. Locations are one-based with UTF-16 columns. It never resolves those paths, imports anything from the input, checks types, or evaluates the source. Dynamic imports, references and nested symbols are not inventoried.

On a trusted computer with a local Docker runner on the default Linux Unix socket, from this repository:

```bash
scratch="$(mktemp -d)"
PYTHONPATH=src python -m scripts.prepare_js_parser --output "$scratch/parser.json"
PYTHONPATH=src python -m scripts.qualify_js_parse --enrollment "$scratch/parser.json"
```

The preparer pins the checked-out build inputs, verifies the staged bytes and builds with no caller-supplied image or executable. It records the exact local image ID, known build inputs and Docker socket identity in a new mode-600 file in a private directory outside this checkout. It refuses overwrites. The verifier checks the immutable ID, fixed entrypoint, non-root user, expected environment, and same socket before running. Keep the enrollment private; it is not cryptographic provenance or user authorization. The trusted operator account, checkout and local daemon remain trust roots. Preparation needs registry access; the fixture run itself is networkless. The harness creates one non-root, read-only, no-mount container per case, drops capabilities and checks memory, CPU and process limits. The runner also verifies that no non-loopback network interface is available and Node filesystem writes are disabled. Requests and responses are capped. Timeout or result errors never fall back to host execution. Only synthetic evidence is uploaded by CI. This is not evidence for running arbitrary code or enabling project-wide analysis.
