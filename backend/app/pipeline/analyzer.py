"""Codebase analyzer generating compact AST repo maps and token-budgeted views."""

import ast
import json
import posixpath
import re
import shutil
import subprocess
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from app.schemas import (
    ClassInfo,
    DataModelInfo,
    DependencyEdge,
    FunctionSig,
    ModuleInfo,
    RepoMap,
    RouteInfo,
)

_IGNORED_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    "node_modules",
    ".next",
    "dist",
    "build",
}
_HIDDEN_FILES = {"docs/KNOWN_ISSUES.md"}
_HTTP_METHODS = {"get", "post", "put", "patch", "delete", "options", "head"}
_MODEL_BASES = {"BaseModel", "SQLModel"}


class BaseCodeAnalyzer(ABC):
    """Language-specific codebase analyzer interface."""

    @abstractmethod
    def analyze(
        self,
        repo_dir: Path,
        *,
        repo_name: str,
        language: str,
        framework: str,
        coverage_by_file: dict[str, float] | None = None,
    ) -> RepoMap:
        """Build a structured RepoMap for the target repository."""


def _collect_file_tree(repo_dir: Path) -> list[str]:
    """Walk repo_dir returning clean relative POSIX file paths, excluding hidden issues."""
    files: list[str] = []
    for path in sorted(repo_dir.rglob("*")):
        if not path.is_file():
            continue
        if any(part in _IGNORED_DIRS for part in path.parts):
            continue
        rel = path.relative_to(repo_dir).as_posix()
        if rel in _HIDDEN_FILES:
            continue
        files.append(rel)
    return files


def _unparse_safe(node: ast.AST | None) -> str:
    if node is None:
        return ""
    try:
        return ast.unparse(node)
    except Exception:
        return ""


def _format_signature(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """Render concise typed parameter and return signature from AST."""
    parts: list[str] = []
    args = fn.args
    positional = list(args.posonlyargs) + list(args.args)
    defaults_pad = [None] * (len(positional) - len(args.defaults)) + list(args.defaults)
    for arg, default in zip(positional, defaults_pad):
        item = arg.arg
        if arg.annotation is not None:
            item += f": {_unparse_safe(arg.annotation)}"
        if default is not None:
            item += f" = {_unparse_safe(default)}"
        parts.append(item)
    if args.vararg is not None:
        va = f"*{args.vararg.arg}"
        if args.vararg.annotation is not None:
            va += f": {_unparse_safe(args.vararg.annotation)}"
        parts.append(va)
    elif args.kwonlyargs:
        parts.append("*")
    for arg, default in zip(args.kwonlyargs, args.kw_defaults):
        item = arg.arg
        if arg.annotation is not None:
            item += f": {_unparse_safe(arg.annotation)}"
        if default is not None:
            item += f" = {_unparse_safe(default)}"
        parts.append(item)
    if args.kwarg is not None:
        ka = f"**{args.kwarg.arg}"
        if args.kwarg.annotation is not None:
            ka += f": {_unparse_safe(args.kwarg.annotation)}"
        parts.append(ka)
    ret = f" -> {_unparse_safe(fn.returns)}" if fn.returns is not None else ""
    prefix = "async def " if isinstance(fn, ast.AsyncFunctionDef) else "def "
    return f"{prefix}{fn.name}({', '.join(parts)}){ret}"


def _extract_router_prefix(tree: ast.Module) -> str:
    """Extract APIRouter(prefix='/...') or Blueprint url_prefix if defined in module."""
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            func_name = _unparse_safe(node.value.func)
            if func_name.endswith("APIRouter") or func_name.endswith("Blueprint"):
                for kw in node.value.keywords:
                    if kw.arg in ("prefix", "url_prefix") and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                        return kw.value.value.rstrip("/")
    return ""


def _extract_routes(tree: ast.Module, module_name: str, prefix: str) -> list[RouteInfo]:
    """Detect FastAPI/Flask route decorators on module functions."""
    routes: list[RouteInfo] = []
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for dec in node.decorator_list:
            if not isinstance(dec, ast.Call) or not isinstance(dec.func, ast.Attribute):
                continue
            attr = dec.func.attr.lower()
            if attr in _HTTP_METHODS:
                sub_path = ""
                if dec.args and isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str):
                    sub_path = dec.args[0].value
                full_path = f"{prefix}{sub_path}" or "/"
                routes.append(
                    RouteInfo(
                        method=attr.upper(),
                        path=full_path,
                        handler=node.name,
                        module=module_name,
                        lineno=node.lineno,
                    )
                )
            elif attr == "route":
                sub_path = ""
                if dec.args and isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str):
                    sub_path = dec.args[0].value
                methods = ["GET"]
                for kw in dec.keywords:
                    if kw.arg == "methods" and isinstance(kw.value, (ast.List, ast.Tuple)):
                        methods = [
                            str(el.value).upper()
                            for el in kw.value.elts
                            if isinstance(el, ast.Constant)
                        ] or ["GET"]
                for m in methods:
                    routes.append(
                        RouteInfo(
                            method=m,
                            path=f"{prefix}{sub_path}" or "/",
                            handler=node.name,
                            module=module_name,
                            lineno=node.lineno,
                        )
                    )
    return routes


def _extract_imports(tree: ast.Module) -> list[str]:
    """Collect imported module names from a Python AST."""
    imports: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.append(node.module)
    return sorted(set(imports))


def _path_to_module(rel_path: str) -> str:
    no_ext = rel_path[:-3] if rel_path.endswith(".py") else rel_path
    dotted = no_ext.replace("/", ".")
    return dotted[:-9] if dotted.endswith(".__init__") else dotted


class PythonASTAnalyzer(BaseCodeAnalyzer):
    """Analyzes Python repositories using stdlib ast."""

    def analyze(
        self,
        repo_dir: Path,
        *,
        repo_name: str,
        language: str = "python",
        framework: str = "fastapi",
        coverage_by_file: dict[str, float] | None = None,
    ) -> RepoMap:
        file_tree = _collect_file_tree(repo_dir)
        py_files = [p for p in file_tree if p.endswith(".py")]
        known_modules = {_path_to_module(p) for p in py_files}
        cov_map = coverage_by_file or {}

        modules: list[ModuleInfo] = []
        routes: list[RouteInfo] = []
        data_models: list[DataModelInfo] = []
        edges: list[DependencyEdge] = []
        test_coverage: dict[str, float | None] = {}
        total_loc = 0

        for rel_path in py_files:
            full_path = repo_dir / rel_path
            source = full_path.read_text(encoding="utf-8", errors="replace")
            loc = len(source.splitlines())
            total_loc += loc
            mod_name = _path_to_module(rel_path)

            try:
                tree = ast.parse(source, filename=rel_path)
            except SyntaxError:
                modules.append(ModuleInfo(module=mod_name, path=rel_path, loc=loc))
                continue

            imports = _extract_imports(tree)
            for imp in imports:
                if imp in known_modules and imp != mod_name:
                    edges.append(DependencyEdge(source=mod_name, target=imp))

            classes: list[ClassInfo] = []
            functions: list[FunctionSig] = []
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    functions.append(
                        FunctionSig(
                            name=node.name,
                            signature=_format_signature(node),
                            lineno=node.lineno,
                            is_async=isinstance(node, ast.AsyncFunctionDef),
                            docstring=(ast.get_docstring(node) or "").splitlines()[0]
                            if ast.get_docstring(node)
                            else "",
                        )
                    )
                elif isinstance(node, ast.ClassDef):
                    bases = [_unparse_safe(b) for b in node.bases if _unparse_safe(b)]
                    methods = [
                        FunctionSig(
                            name=m.name,
                            signature=_format_signature(m),
                            lineno=m.lineno,
                            is_async=isinstance(m, ast.AsyncFunctionDef),
                            docstring=(ast.get_docstring(m) or "").splitlines()[0]
                            if ast.get_docstring(m)
                            else "",
                        )
                        for m in node.body
                        if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))
                    ]
                    classes.append(
                        ClassInfo(
                            name=node.name,
                            bases=bases,
                            lineno=node.lineno,
                            docstring=(ast.get_docstring(node) or "").splitlines()[0]
                            if ast.get_docstring(node)
                            else "",
                            methods=methods,
                        )
                    )
                    is_dc = any(
                        (
                            _unparse_safe(d.func)
                            if isinstance(d, ast.Call)
                            else _unparse_safe(d)
                        ).endswith("dataclass")
                        for d in node.decorator_list
                    )
                    base_leafs = {b.split(".")[-1] for b in bases}
                    if is_dc or (base_leafs & _MODEL_BASES):
                        kind = "dataclass" if is_dc else ("sqlmodel" if "SQLModel" in base_leafs else "pydantic")
                        fields: list[str] = []
                        for stmt in node.body:
                            if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                                fields.append(f"{stmt.target.id}: {_unparse_safe(stmt.annotation)}")
                        data_models.append(
                            DataModelInfo(name=node.name, kind=kind, module=mod_name, fields=fields)
                        )

            prefix = _extract_router_prefix(tree)
            routes.extend(_extract_routes(tree, mod_name, prefix))

            file_cov = cov_map.get(rel_path)
            if not rel_path.startswith("tests/"):
                test_coverage[rel_path] = file_cov

            mod_doc = (ast.get_docstring(tree) or "").splitlines()[0] if ast.get_docstring(tree) else ""
            modules.append(
                ModuleInfo(
                    module=mod_name,
                    path=rel_path,
                    loc=loc,
                    docstring=mod_doc,
                    imports=imports,
                    classes=classes,
                    functions=functions,
                    coverage_pct=file_cov,
                )
            )

        return RepoMap(
            repo_name=repo_name,
            language=language,
            framework=framework,
            total_files=len(file_tree),
            total_loc=total_loc,
            file_tree=file_tree,
            modules=modules,
            routes=routes,
            data_models=data_models,
            dependency_graph=edges,
            test_coverage=test_coverage,
        )


def _resolve_js_import(importer_rel: str, spec: str, known_paths: set[str]) -> str | None:
    """Resolve relative JS/TS import specifier to a known repository POSIX path."""
    if not spec.startswith("."):
        return None
    base_dir = posixpath.dirname(importer_rel)
    joined = posixpath.normpath(posixpath.join(base_dir, spec))
    for candidate in (
        joined,
        f"{joined}.ts",
        f"{joined}.tsx",
        f"{joined}.js",
        f"{joined}.jsx",
        f"{joined}/index.ts",
        f"{joined}/index.js",
    ):
        if candidate in known_paths:
            return candidate
    return None


def _js_path_to_module(rel_path: str) -> str:
    stem = re.sub(r"\.(tsx?|jsx?)$", "", rel_path)
    return stem.replace("/", ".")


def _extract_with_tree_sitter(source: str, rel_path: str) -> dict[str, Any] | None:
    """Extract imports, functions, classes, interfaces, and routes via tree-sitter bindings."""
    try:
        import tree_sitter  # type: ignore[import-not-found]
        import tree_sitter_javascript as tsjs  # type: ignore[import-not-found]
        import tree_sitter_typescript as tsts  # type: ignore[import-not-found]
    except ImportError:
        return None

    if rel_path.endswith(".tsx"):
        lang = tree_sitter.Language(tsts.language_tsx())
    elif rel_path.endswith(".ts"):
        lang = tree_sitter.Language(tsts.language_typescript())
    else:
        lang = tree_sitter.Language(tsjs.language())

    parser = tree_sitter.Parser(lang)
    src_bytes = source.encode("utf-8")
    tree = parser.parse(src_bytes)

    def txt(node: Any) -> str:
        return src_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace")

    imports: list[str] = []
    functions: list[dict[str, Any]] = []
    classes: list[dict[str, Any]] = []
    data_models: list[dict[str, Any]] = []
    routes: list[dict[str, Any]] = []

    def walk(node: Any) -> None:
        ntype = node.type
        if ntype == "import_statement":
            for child in node.children:
                if child.type == "string":
                    imports.append(txt(child).strip("\"'`"))
        elif ntype == "function_declaration":
            name_node = node.child_by_field_name("name")
            params_node = node.child_by_field_name("parameters")
            ret_node = node.child_by_field_name("return_type")
            if name_node is not None:
                is_async = txt(node).lstrip().startswith(("async ", "export async "))
                sig_prefix = "async function " if is_async else "function "
                ret = txt(ret_node) if ret_node is not None else ""
                functions.append(
                    {
                        "name": txt(name_node),
                        "signature": f"{sig_prefix}{txt(name_node)}{txt(params_node) if params_node else '()'}{ret}",
                        "lineno": node.start_point[0] + 1,
                        "is_async": is_async,
                    }
                )
        elif ntype == "class_declaration":
            name_node = node.child_by_field_name("name")
            if name_node is not None:
                methods: list[dict[str, Any]] = []
                body = node.child_by_field_name("body")
                if body is not None:
                    for member in body.children:
                        if member.type == "method_definition":
                            mname = member.child_by_field_name("name")
                            mparams = member.child_by_field_name("parameters")
                            if mname is not None:
                                methods.append(
                                    {
                                        "name": txt(mname),
                                        "signature": f"{txt(mname)}{txt(mparams) if mparams else '()'}",
                                        "lineno": member.start_point[0] + 1,
                                        "is_async": txt(member).lstrip().startswith("async "),
                                    }
                                )
                classes.append(
                    {
                        "name": txt(name_node),
                        "bases": [],
                        "lineno": node.start_point[0] + 1,
                        "methods": methods,
                    }
                )
        elif ntype in ("interface_declaration", "type_alias_declaration"):
            name_node = node.child_by_field_name("name")
            if name_node is not None:
                raw = txt(node)
                field_lines = [
                    ln.strip().rstrip(";,")
                    for ln in raw.splitlines()[1:-1]
                    if ":" in ln and not ln.strip().startswith("//")
                ]
                data_models.append(
                    {
                        "name": txt(name_node),
                        "kind": "typescript_interface" if ntype == "interface_declaration" else "typescript_type",
                        "fields": field_lines[:20],
                    }
                )
        elif ntype == "call_expression":
            fn_node = node.child_by_field_name("function")
            args_node = node.child_by_field_name("arguments")
            if fn_node is not None and fn_node.type == "member_expression" and args_node is not None:
                prop = fn_node.child_by_field_name("property")
                if prop is not None and txt(prop).lower() in _HTTP_METHODS:
                    str_args = [c for c in args_node.children if c.type == "string"]
                    if str_args:
                        routes.append(
                            {
                                "method": txt(prop).upper(),
                                "path": txt(str_args[0]).strip("\"'`"),
                                "handler": txt(fn_node.child_by_field_name("object") or prop),
                                "lineno": node.start_point[0] + 1,
                            }
                        )
        for child in node.children:
            walk(child)

    walk(tree.root_node)
    return {
        "imports": sorted(set(imports)),
        "functions": functions,
        "classes": classes,
        "data_models": data_models,
        "routes": routes,
    }


_TS_AST_NODE_SCRIPT = r"""
const fs = require("fs");
const path = require("path");
const tsPath = process.argv[1];
const payload = JSON.parse(fs.readFileSync(0, "utf8"));
const ts = require(tsPath);
const httpMethods = new Set(["get", "post", "put", "patch", "delete", "options", "head"]);
const out = {};

for (const item of payload) {
  const sf = ts.createSourceFile(item.rel, item.src, ts.ScriptTarget.Latest, true);
  const imports = new Set();
  const functions = [];
  const classes = [];
  const data_models = [];
  const routes = [];

  function visit(node) {
    if (ts.isImportDeclaration(node) && ts.isStringLiteral(node.moduleSpecifier)) {
      imports.add(node.moduleSpecifier.text);
    } else if (ts.isFunctionDeclaration(node) && node.name) {
      const params = node.parameters.map(p => p.getText(sf)).join(", ");
      const ret = node.type ? ": " + node.type.getText(sf) : "";
      const isAsync = !!(node.modifiers && node.modifiers.some(m => m.kind === ts.SyntaxKind.AsyncKeyword));
      const line = sf.getLineAndCharacterOfPosition(node.getStart(sf)).line + 1;
      functions.push({
        name: node.name.text,
        signature: `${isAsync ? "async " : ""}function ${node.name.text}(${params})${ret}`,
        lineno: line,
        is_async: isAsync
      });
    } else if (ts.isClassDeclaration(node) && node.name) {
      const bases = (node.heritageClauses || []).flatMap(h => h.types.map(t => t.expression.getText(sf)));
      const methods = [];
      for (const m of node.members) {
        if (ts.isMethodDeclaration(m) && m.name) {
          const mParams = m.parameters.map(p => p.getText(sf)).join(", ");
          const mRet = m.type ? ": " + m.type.getText(sf) : "";
          const isAsync = !!(m.modifiers && m.modifiers.some(md => md.kind === ts.SyntaxKind.AsyncKeyword));
          methods.push({
            name: m.name.getText(sf),
            signature: `${isAsync ? "async " : ""}${m.name.getText(sf)}(${mParams})${mRet}`,
            lineno: sf.getLineAndCharacterOfPosition(m.getStart(sf)).line + 1,
            is_async: isAsync
          });
        }
      }
      classes.push({
        name: node.name.text,
        bases,
        lineno: sf.getLineAndCharacterOfPosition(node.getStart(sf)).line + 1,
        methods
      });
      if (bases.includes("Error")) {
        data_models.push({ name: node.name.text, kind: "typescript_class", fields: [] });
      }
    } else if (ts.isInterfaceDeclaration(node)) {
      const fields = node.members
        .filter(m => ts.isPropertySignature(m) && m.name)
        .map(m => `${m.name.getText(sf)}: ${m.type ? m.type.getText(sf) : "unknown"}`);
      data_models.push({ name: node.name.text, kind: "typescript_interface", fields });
    } else if (ts.isTypeAliasDeclaration(node)) {
      data_models.push({ name: node.name.text, kind: "typescript_type", fields: [node.type.getText(sf).slice(0, 120)] });
    } else if (
      ts.isCallExpression(node) &&
      ts.isPropertyAccessExpression(node.expression) &&
      httpMethods.has(node.expression.name.text.toLowerCase()) &&
      node.arguments.length >= 2 &&
      ts.isStringLiteral(node.arguments[0])
    ) {
      routes.push({
        method: node.expression.name.text.toUpperCase(),
        path: node.arguments[0].text,
        handler: node.expression.expression.getText(sf),
        lineno: sf.getLineAndCharacterOfPosition(node.getStart(sf)).line + 1
      });
    }
    ts.forEachChild(node, visit);
  }
  visit(sf);
  out[item.rel] = { imports: Array.from(imports).sort(), functions, classes, data_models, routes };
}
process.stdout.write(JSON.stringify(out));
"""


def _find_typescript_package(repo_dir: Path) -> Path | None:
    """Locate an installed TypeScript compiler module for AST parsing without modifying repo."""
    candidates = [
        repo_dir / "node_modules" / "typescript",
        Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "inventory-service" / "node_modules" / "typescript",
        Path(__file__).resolve().parents[3] / "frontend" / "node_modules" / "typescript",
    ]
    for cand in candidates:
        if (cand / "package.json").is_file():
            return cand.resolve()
    return None


def _extract_batch_with_tsc_ast(repo_dir: Path, sources: list[tuple[str, str]]) -> dict[str, dict[str, Any]] | None:
    """Parse JS/TS files via Node TypeScript compiler AST when tree-sitter wheels are absent."""
    node_bin = shutil.which("node")
    ts_pkg = _find_typescript_package(repo_dir)
    if not node_bin or not ts_pkg or not sources:
        return None
    try:
        proc = subprocess.run(
            [node_bin, "-e", _TS_AST_NODE_SCRIPT, str(ts_pkg)],
            input=json.dumps([{"rel": rel, "src": src} for rel, src in sources]),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return json.loads(proc.stdout)
    except Exception:
        return None
    return None


def _extract_js_regex_fallback(source: str) -> dict[str, Any]:
    """Dependency-free JS/TS structural fallback extractor for bare test environments."""
    imports = sorted(
        set(
            re.findall(r"""import\s+[^;]*?from\s+["']([^"']+)["']""", source)
            + re.findall(r"""require\(\s*["']([^"']+)["']\s*\)""", source)
        )
    )
    functions: list[dict[str, Any]] = []
    classes: list[dict[str, Any]] = []
    data_models: list[dict[str, Any]] = []
    routes: list[dict[str, Any]] = []

    lines = source.splitlines()
    for lineno, line in enumerate(lines, start=1):
        fn_m = re.match(r"^\s*(?:export\s+)?(async\s+)?function\s+([A-Za-z_]\w*)\s*\(([^)]*)\)", line)
        if fn_m:
            is_async = bool(fn_m.group(1))
            name = fn_m.group(2)
            functions.append(
                {
                    "name": name,
                    "signature": f"{'async ' if is_async else ''}function {name}({fn_m.group(3).strip()})",
                    "lineno": lineno,
                    "is_async": is_async,
                }
            )
        cls_m = re.match(r"^\s*(?:export\s+)?class\s+([A-Za-z_]\w*)(?:\s+extends\s+([A-Za-z_]\w*))?", line)
        if cls_m:
            bases = [cls_m.group(2)] if cls_m.group(2) else []
            classes.append({"name": cls_m.group(1), "bases": bases, "lineno": lineno, "methods": []})
        iface_m = re.match(r"^\s*(?:export\s+)?interface\s+([A-Za-z_]\w*)", line)
        if iface_m:
            data_models.append({"name": iface_m.group(1), "kind": "typescript_interface", "fields": []})
        route_m = re.search(
            r"""\b([A-Za-z_]\w*)\.(get|post|put|patch|delete)\(\s*["']([^"']+)["']""",
            line,
            flags=re.IGNORECASE,
        )
        if route_m:
            routes.append(
                {
                    "method": route_m.group(2).upper(),
                    "path": route_m.group(3),
                    "handler": route_m.group(1),
                    "lineno": lineno,
                }
            )

    return {
        "imports": imports,
        "functions": functions,
        "classes": classes,
        "data_models": data_models,
        "routes": routes,
    }


class TreeSitterJSAnalyzer(BaseCodeAnalyzer):
    """JS/TS repository analyzer using tree-sitter (with TypeScript AST / regex fallback)."""

    def analyze(
        self,
        repo_dir: Path,
        *,
        repo_name: str,
        language: str = "typescript",
        framework: str = "express",
        coverage_by_file: dict[str, float] | None = None,
    ) -> RepoMap:
        file_tree = _collect_file_tree(repo_dir)
        js_files = [p for p in file_tree if p.endswith((".js", ".jsx", ".ts", ".tsx"))]
        known_paths = set(js_files)
        cov_map = coverage_by_file or {}

        file_sources = [
            (rel_path, (repo_dir / rel_path).read_text(encoding="utf-8", errors="replace"))
            for rel_path in js_files
        ]

        # Try tree-sitter first; if unavailable in environment, batch-parse via tsc AST once.
        parsed_by_file: dict[str, dict[str, Any]] = {}
        needs_fallback: list[tuple[str, str]] = []
        for rel_path, src in file_sources:
            ts_res = _extract_with_tree_sitter(src, rel_path)
            if ts_res is not None:
                parsed_by_file[rel_path] = ts_res
            else:
                needs_fallback.append((rel_path, src))

        if needs_fallback:
            tsc_batch = _extract_batch_with_tsc_ast(repo_dir, needs_fallback) or {}
            for rel_path, src in needs_fallback:
                parsed_by_file[rel_path] = tsc_batch.get(rel_path) or _extract_js_regex_fallback(src)

        modules: list[ModuleInfo] = []
        routes: list[RouteInfo] = []
        data_models: list[DataModelInfo] = []
        edges: list[DependencyEdge] = []
        test_coverage: dict[str, float | None] = {}
        total_loc = 0

        for rel_path, src in file_sources:
            loc = len(src.splitlines())
            total_loc += loc
            mod_name = _js_path_to_module(rel_path)
            parsed = parsed_by_file.get(rel_path, {})

            imports = list(parsed.get("imports", []))
            for imp in imports:
                resolved = _resolve_js_import(rel_path, imp, known_paths)
                if resolved and resolved != rel_path:
                    edges.append(DependencyEdge(source=mod_name, target=_js_path_to_module(resolved)))

            functions = [FunctionSig(**fn) for fn in parsed.get("functions", [])]
            classes = [
                ClassInfo(
                    name=cls["name"],
                    bases=cls.get("bases", []),
                    lineno=cls.get("lineno", 1),
                    methods=[FunctionSig(**m) for m in cls.get("methods", [])],
                )
                for cls in parsed.get("classes", [])
            ]
            for dm in parsed.get("data_models", []):
                data_models.append(
                    DataModelInfo(
                        name=dm["name"],
                        kind=dm.get("kind", "typescript_interface"),
                        module=mod_name,
                        fields=dm.get("fields", []),
                    )
                )
            for rt in parsed.get("routes", []):
                routes.append(
                    RouteInfo(
                        method=rt["method"],
                        path=rt["path"],
                        handler=rt.get("handler", ""),
                        module=mod_name,
                        lineno=rt.get("lineno", 1),
                    )
                )

            file_cov = cov_map.get(rel_path)
            if not rel_path.startswith(("tests/", "tests_hidden/")):
                test_coverage[rel_path] = file_cov

            modules.append(
                ModuleInfo(
                    module=mod_name,
                    path=rel_path,
                    loc=loc,
                    imports=imports,
                    classes=classes,
                    functions=functions,
                    coverage_pct=file_cov,
                )
            )

        return RepoMap(
            repo_name=repo_name,
            language=language,
            framework=framework,
            total_files=len(file_tree),
            total_loc=total_loc,
            file_tree=file_tree,
            modules=modules,
            routes=routes,
            data_models=data_models,
            dependency_graph=edges,
            test_coverage=test_coverage,
        )


TreeSitterJSStubAnalyzer = TreeSitterJSAnalyzer


def analyze_repository(
    repo_dir: Path,
    *,
    repo_name: str,
    language: str,
    framework: str,
    coverage_by_file: dict[str, float] | None = None,
) -> RepoMap:
    """Dispatch repository analysis to the appropriate language analyzer."""
    lang = language.lower().strip()
    if lang in ("javascript", "typescript", "js", "ts"):
        analyzer: BaseCodeAnalyzer = TreeSitterJSAnalyzer()
    else:
        analyzer = PythonASTAnalyzer()
    return analyzer.analyze(
        repo_dir,
        repo_name=repo_name,
        language=lang,
        framework=framework,
        coverage_by_file=coverage_by_file,
    )


def estimate_tokens(data: Any) -> int:
    """Approximate LLM token count (~4 chars/token) for JSON payloads."""
    raw = json.dumps(data, separators=(",", ":"))
    return max(1, (len(raw) + 3) // 4)


def trim_repo_map_to_budget(
    repo_map: RepoMap | dict[str, Any],
    max_tokens: int,
    *,
    priority_modules: list[str] | None = None,
) -> tuple[dict[str, Any], int, bool]:
    """Trim a RepoMap to fit within max_tokens, prioritizing named modules."""
    data = repo_map.model_dump() if isinstance(repo_map, RepoMap) else json.loads(json.dumps(repo_map))
    current_tokens = estimate_tokens(data)
    if current_tokens <= max_tokens:
        return data, current_tokens, False

    priorities = {p.lower() for p in (priority_modules or [])}

    def _is_priority(mod: dict[str, Any]) -> bool:
        name = str(mod.get("module", "")).lower()
        path = str(mod.get("path", "")).lower()
        return any(p in name or p in path for p in priorities)

    # Sort modules so non-priority & test modules are trimmed/dropped before priority modules.
    modules: list[dict[str, Any]] = list(data.get("modules", []))
    modules.sort(
        key=lambda m: (
            0 if _is_priority(m) else (2 if str(m.get("path", "")).startswith("tests/") else 1),
            -len(m.get("functions", [])) - len(m.get("classes", [])),
        )
    )
    data["modules"] = modules

    # Pass 1: strip docstrings and imports from non-priority modules.
    for mod in data["modules"]:
        if not _is_priority(mod):
            mod["docstring"] = ""
            mod["imports"] = []
            for fn in mod.get("functions", []):
                fn["docstring"] = ""
            for cls in mod.get("classes", []):
                cls["docstring"] = ""
                for m in cls.get("methods", []):
                    m["docstring"] = ""
        if estimate_tokens(data) <= max_tokens:
            return data, estimate_tokens(data), True

    # Pass 2: drop test modules and non-priority modules from the tail while preserving priority modules.
    while len(data["modules"]) > 1 and estimate_tokens(data) > max_tokens:
        last = data["modules"][-1]
        if _is_priority(last) and any(not _is_priority(m) for m in data["modules"]):
            break
        if _is_priority(last):
            break
        data["modules"].pop()
        if estimate_tokens(data) <= max_tokens:
            return data, estimate_tokens(data), True

    # Pass 3: trim file_tree, dependency_graph, non-priority data_model fields, and non-priority routes.
    if estimate_tokens(data) > max_tokens and len(data.get("file_tree", [])) > 5:
        data["file_tree"] = data["file_tree"][:5] + ["..."]
    while data.get("dependency_graph") and estimate_tokens(data) > max_tokens:
        data["dependency_graph"].pop()
    for model in data.get("data_models", []):
        if estimate_tokens(data) <= max_tokens:
            return data, estimate_tokens(data), True
        if not any(p in str(model.get("module", "")).lower() for p in priorities):
            model["fields"] = []
    while len(data.get("data_models", [])) > 0 and estimate_tokens(data) > max_tokens:
        idx_non_prio = next(
            (i for i, m in enumerate(data["data_models"]) if not any(p in str(m.get("module", "")).lower() for p in priorities)),
            None,
        )
        if idx_non_prio is None:
            break
        data["data_models"].pop(idx_non_prio)
    while len(data.get("routes", [])) > 0 and estimate_tokens(data) > max_tokens:
        idx_non_prio = next(
            (i for i, r in enumerate(data["routes"]) if not any(p in str(r.get("module", "")).lower() for p in priorities)),
            None,
        )
        if idx_non_prio is None:
            break
        data["routes"].pop(idx_non_prio)

    # Pass 4: last-resort trimming if budget is extremely tight.
    for key in ("routes", "data_models", "modules", "file_tree"):
        while data.get(key) and estimate_tokens(data) > max_tokens:
            data[key].pop()

    return data, estimate_tokens(data), True
