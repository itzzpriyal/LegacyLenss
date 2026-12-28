"""
Tree-sitter Multi-Language AST Parser.

Supports Python, Java, JavaScript, and TypeScript/TSX via official tree-sitter
grammars, extracting:
  - Cyclomatic & Cognitive Complexity (file & per-function)
  - Function-level & Class-level metrics + LCOM-inspired cohesion
  - Import resolution, unused imports, and dead/unreachable code
  - Intra/cross-file call graph edges
  - Token-normalized hashes for structural clone detection
"""
import hashlib
import os
import re
import sys
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Set, Tuple

import tree_sitter
import tree_sitter_java as ts_java
import tree_sitter_javascript as ts_js
import tree_sitter_python as ts_python
import tree_sitter_typescript as ts_ts

from app.services.parsers.base import BaseParser, FeatureVector


@dataclass(frozen=True)
class LanguageSpec:
    name: str
    extensions: Tuple[str, ...]
    language: tree_sitter.Language
    function_nodes: Tuple[str, ...]
    class_nodes: Tuple[str, ...]
    branch_nodes: Tuple[str, ...]
    nesting_nodes: Tuple[str, ...]
    import_nodes: Tuple[str, ...]
    call_nodes: Tuple[str, ...]
    terminator_nodes: Tuple[str, ...]


def _build_specs() -> Dict[str, LanguageSpec]:
    py_lang = tree_sitter.Language(ts_python.language())
    java_lang = tree_sitter.Language(ts_java.language())
    js_lang = tree_sitter.Language(ts_js.language())
    ts_lang = tree_sitter.Language(ts_ts.language_typescript())
    tsx_lang = tree_sitter.Language(ts_ts.language_tsx())

    return {
        "python": LanguageSpec(
            name="python",
            extensions=(".py",),
            language=py_lang,
            function_nodes=("function_definition",),
            class_nodes=("class_definition",),
            branch_nodes=(
                "if_statement", "elif_clause", "for_statement", "while_statement",
                "except_clause", "with_statement", "conditional_expression",
                "boolean_operator", "list_comprehension", "dictionary_comprehension",
                "set_comprehension", "generator_expression",
            ),
            nesting_nodes=(
                "if_statement", "for_statement", "while_statement",
                "try_statement", "with_statement", "function_definition",
            ),
            import_nodes=("import_statement", "import_from_statement"),
            call_nodes=("call",),
            terminator_nodes=("return_statement", "raise_statement", "break_statement", "continue_statement"),
        ),
        "java": LanguageSpec(
            name="java",
            extensions=(".java",),
            language=java_lang,
            function_nodes=("method_declaration", "constructor_declaration"),
            class_nodes=("class_declaration", "interface_declaration", "enum_declaration", "record_declaration"),
            branch_nodes=(
                "if_statement", "for_statement", "enhanced_for_statement",
                "while_statement", "do_statement", "catch_clause",
                "switch_expression", "switch_block_statement_group",
                "ternary_expression", "binary_expression",
            ),
            nesting_nodes=(
                "if_statement", "for_statement", "enhanced_for_statement",
                "while_statement", "do_statement", "try_statement", "switch_expression",
            ),
            import_nodes=("import_declaration",),
            call_nodes=("method_invocation", "object_creation_expression"),
            terminator_nodes=("return_statement", "throw_statement", "break_statement", "continue_statement"),
        ),
        "javascript": LanguageSpec(
            name="javascript",
            extensions=(".js", ".jsx", ".mjs", ".cjs"),
            language=js_lang,
            function_nodes=(
                "function_declaration", "function_expression", "arrow_function",
                "method_definition", "generator_function_declaration",
            ),
            class_nodes=("class_declaration", "class"),
            branch_nodes=(
                "if_statement", "for_statement", "for_in_statement",
                "while_statement", "do_statement", "catch_clause",
                "switch_case", "ternary_expression", "binary_expression",
            ),
            nesting_nodes=(
                "if_statement", "for_statement", "for_in_statement",
                "while_statement", "do_statement", "try_statement", "switch_statement",
            ),
            import_nodes=("import_statement",),
            call_nodes=("call_expression", "new_expression"),
            terminator_nodes=("return_statement", "throw_statement", "break_statement", "continue_statement"),
        ),
        "typescript": LanguageSpec(
            name="typescript",
            extensions=(".ts",),
            language=ts_lang,
            function_nodes=(
                "function_declaration", "function_expression", "arrow_function",
                "method_definition", "generator_function_declaration",
            ),
            class_nodes=("class_declaration", "abstract_class_declaration", "interface_declaration"),
            branch_nodes=(
                "if_statement", "for_statement", "for_in_statement",
                "while_statement", "do_statement", "catch_clause",
                "switch_case", "ternary_expression", "binary_expression",
            ),
            nesting_nodes=(
                "if_statement", "for_statement", "for_in_statement",
                "while_statement", "do_statement", "try_statement", "switch_statement",
            ),
            import_nodes=("import_statement",),
            call_nodes=("call_expression", "new_expression"),
            terminator_nodes=("return_statement", "throw_statement", "break_statement", "continue_statement"),
        ),
        "tsx": LanguageSpec(
            name="typescript",
            extensions=(".tsx",),
            language=tsx_lang,
            function_nodes=(
                "function_declaration", "function_expression", "arrow_function",
                "method_definition",
            ),
            class_nodes=("class_declaration", "abstract_class_declaration", "interface_declaration"),
            branch_nodes=(
                "if_statement", "for_statement", "for_in_statement",
                "while_statement", "do_statement", "catch_clause",
                "switch_case", "ternary_expression", "binary_expression",
            ),
            nesting_nodes=(
                "if_statement", "for_statement", "for_in_statement",
                "while_statement", "do_statement", "try_statement", "switch_statement",
            ),
            import_nodes=("import_statement",),
            call_nodes=("call_expression", "new_expression"),
            terminator_nodes=("return_statement", "throw_statement", "break_statement", "continue_statement"),
        ),
    }


LANGUAGE_SPECS = _build_specs()

_SECRET_RE = re.compile(
    r'(?i)(password|passwd|pwd|secret|secret_key|private_key|db_password|connection_string)\s*[:=]\s*["\'][^"\']{4,}["\']'
)
_API_KEY_RE = re.compile(
    r'(?i)((api[_\-]?key|apikey|access[_\-]?key|auth_token)\s*[:=]\s*["\'][A-Za-z0-9_\-\.]{16,}["\']|AKIA[0-9A-Z]{16}|sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{36,})'
)


class TreeSitterParser(BaseParser):
    """Unified Tree-sitter parser for a configured language specification."""

    def __init__(self, spec_key: str):
        self.spec = LANGUAGE_SPECS[spec_key]
        self._parser = tree_sitter.Parser(self.spec.language)

    @property
    def supported_extensions(self) -> List[str]:
        return list(self.spec.extensions)

    @property
    def language_name(self) -> str:
        return self.spec.name

    def parse(self, file_path: str, project_root: str) -> FeatureVector:
        fv = FeatureVector(file_path=file_path, language=self.spec.name)
        try:
            with open(file_path, "rb") as f:
                raw = f.read()
            source = raw.decode("utf-8", errors="replace")
            lines = source.splitlines()
            fv.loc = len(lines)
            fv.file_size_bytes = len(raw)

            tree = self._parser.parse(raw)
            root = tree.root_node

            # Extract imports & classify
            imports, imported_symbols = self._extract_imports(root, raw)
            fv.imports = imports
            fv.import_count = len(imports)
            fv.internal_dep_count, fv.external_dep_count = self._classify_imports(
                imports, project_root, file_path
            )

            # Extract classes, functions, complexity, calls, dead code
            functions_detail, calls = self._analyze_functions(root, raw)
            classes_detail = self._analyze_classes(root, raw, functions_detail)

            fv.functions_detail = functions_detail
            fv.classes_detail = classes_detail
            fv.num_functions = len(functions_detail)
            fv.function_names = [fn["name"] for fn in functions_detail]
            fv.num_classes = len(classes_detail)
            fv.class_names = [c["name"] for c in classes_detail]
            fv.calls = calls

            if functions_detail:
                fv.cyclomatic_complexity = round(
                    sum(fn["cyclomatic_complexity"] for fn in functions_detail) / len(functions_detail), 2
                )
                fv.cognitive_complexity = round(
                    sum(fn["cognitive_complexity"] for fn in functions_detail) / len(functions_detail), 2
                )
                fv.max_nesting_depth = max(fn["nesting_depth"] for fn in functions_detail)
            else:
                fv.cyclomatic_complexity = float(self._cyclomatic_for_node(root, raw))
                fv.cognitive_complexity = float(self._cognitive_for_node(root, raw))
                fv.max_nesting_depth = self._max_nesting(root)

            # God classes & long methods
            god_classes = [
                c["name"] for c in classes_detail
                if c["method_count"] >= self.GOD_CLASS_METHOD_THRESHOLD or c["loc"] >= self.GOD_CLASS_LOC_THRESHOLD
            ]
            long_methods = [
                fn["name"] for fn in functions_detail
                if fn["loc"] >= self.LONG_METHOD_THRESHOLD
            ]
            fv.has_god_class = len(god_classes) > 0
            fv.god_class_names = god_classes
            fv.has_long_methods = len(long_methods) > 0
            fv.long_method_names = long_methods

            # Cohesion (average class cohesion, 1.0 if no classes)
            if classes_detail:
                fv.cohesion_score = round(
                    sum(c["cohesion"] for c in classes_detail) / len(classes_detail), 3
                )

            # Unused imports & unreachable dead code
            fv.unused_imports = self._detect_unused_imports(root, raw, imported_symbols)
            fv.dead_code = self._detect_dead_code(root, raw)

            # Security quick flags
            fv.has_hardcoded_secrets = bool(_SECRET_RE.search(source))
            fv.has_hardcoded_api_keys = bool(_API_KEY_RE.search(source))

            # Token-normalized hashes for clone detection
            fv.token_hashes = self._compute_token_hashes(root, raw)

        except Exception as e:
            fv.parse_error = str(e)
        return fv

    # ── Helpers ────────────────────────────────────────────────────────────────

    @staticmethod
    def _text(node: tree_sitter.Node, raw: bytes) -> str:
        return raw[node.start_byte:node.end_byte].decode("utf-8", errors="replace")

    def _node_name(self, node: tree_sitter.Node, raw: bytes) -> str:
        name_node = node.child_by_field_name("name")
        if name_node:
            return self._text(name_node, raw)
        # Arrow functions assigned to variable_declarator
        if node.parent and node.parent.type in ("variable_declarator", "assignment_expression", "pair"):
            left = node.parent.child_by_field_name("name") or node.parent.child_by_field_name("left") or node.parent.child_by_field_name("key")
            if left:
                return self._text(left, raw)
        return f"<anonymous@{node.start_point[0] + 1}>"

    def _extract_imports(self, root: tree_sitter.Node, raw: bytes) -> Tuple[List[str], List[Tuple[str, str]]]:
        """Returns (module_names, [(symbol_used_in_file, module_label)])."""
        imports: List[str] = []
        symbols: List[Tuple[str, str]] = []

        def walk(n: tree_sitter.Node):
            if n.type in self.spec.import_nodes:
                txt = self._text(n, raw).strip()
                if self.spec.name == "python":
                    if n.type == "import_statement":
                        for ch in n.named_children:
                            mod = self._text(ch, raw).split(" as ")[0].strip()
                            alias = self._text(ch, raw).split(" as ")[-1].strip().split(".")[0]
                            if mod:
                                imports.append(mod)
                                symbols.append((alias, mod))
                    elif n.type == "import_from_statement":
                        mod_node = n.child_by_field_name("module_name")
                        mod = self._text(mod_node, raw) if mod_node else ""
                        if mod:
                            imports.append(mod)
                        # Imported names
                        for ch in n.named_children:
                            if ch != mod_node and ch.type in ("dotted_name", "aliased_import", "identifier"):
                                part = self._text(ch, raw)
                                sym = part.split(" as ")[-1].strip()
                                if sym and sym != "*":
                                    symbols.append((sym, mod or sym))
                elif self.spec.name == "java":
                    cleaned = txt.replace("import ", "").replace("static ", "").rstrip(";").strip()
                    if cleaned:
                        imports.append(cleaned)
                        sym = cleaned.split(".")[-1]
                        if sym != "*":
                            symbols.append((sym, cleaned))
                else:
                    # JS/TS import_statement
                    src_node = n.child_by_field_name("source")
                    if src_node:
                        mod = self._text(src_node, raw).strip("\"'`")
                        imports.append(mod)
                        for ch in self._iter_nodes(n):
                            if ch.type == "identifier" and ch.parent and ch.parent.type in (
                                "import_clause", "import_specifier", "namespace_import"
                            ):
                                symbols.append((self._text(ch, raw), mod))
                return
            # Also catch JS/TS require('...')
            if self.spec.name in ("javascript", "typescript") and n.type == "call_expression":
                fn_node = n.child_by_field_name("function")
                if fn_node and self._text(fn_node, raw) == "require":
                    args = n.child_by_field_name("arguments")
                    if args and args.named_child_count > 0:
                        arg0 = self._text(args.named_children[0], raw).strip("\"'`")
                        if arg0:
                            imports.append(arg0)
            for ch in n.children:
                walk(ch)

        walk(root)
        return imports, symbols

    def _classify_imports(self, imports: List[str], project_root: str, file_path: str) -> Tuple[int, int]:
        stdlib = set(sys.stdlib_module_names) if hasattr(sys, "stdlib_module_names") else set()
        internal = 0
        external = 0
        file_dir = os.path.dirname(file_path)

        for imp in imports:
            if self.spec.name in ("javascript", "typescript"):
                if imp.startswith(".") or imp.startswith("@/"):
                    internal += 1
                else:
                    external += 1
            elif self.spec.name == "python":
                top = imp.split(".")[0]
                if top in stdlib:
                    external += 1
                else:
                    rel = imp.lstrip(".").replace(".", os.sep)
                    if (
                        imp.startswith(".")
                        or os.path.exists(os.path.join(project_root, rel + ".py"))
                        or os.path.exists(os.path.join(project_root, rel, "__init__.py"))
                        or os.path.exists(os.path.join(file_dir, rel + ".py"))
                    ):
                        internal += 1
                    else:
                        external += 1
            else:  # java
                if imp.startswith(("java.", "javax.", "org.springframework", "org.junit", "com.google")):
                    external += 1
                else:
                    rel = imp.replace(".", os.sep) + ".java"
                    if os.path.exists(os.path.join(project_root, rel)):
                        internal += 1
                    else:
                        external += 1
        return internal, external

    def _iter_nodes(self, node: tree_sitter.Node):
        yield node
        for ch in node.children:
            yield from self._iter_nodes(ch)

    def _cyclomatic_for_node(self, node: tree_sitter.Node, raw: bytes) -> int:
        cc = 1
        for n in self._iter_nodes(node):
            if n.type in self.spec.branch_nodes:
                if n.type == "binary_expression":
                    txt = self._text(n, raw)
                    if "&&" in txt or "||" in txt:
                        cc += 1
                else:
                    cc += 1
        return cc

    def _cognitive_for_node(self, node: tree_sitter.Node, raw: bytes, depth: int = 0) -> int:
        """Sonar-style cognitive complexity: +1 per control flow + nesting penalty."""
        score = 0
        for ch in node.children:
            inc_nesting = ch.type in self.spec.nesting_nodes
            if ch.type in self.spec.branch_nodes:
                if ch.type == "binary_expression":
                    txt = self._text(ch, raw)
                    if "&&" in txt or "||" in txt:
                        score += 1
                elif ch.type == "elif_clause":
                    score += 1
                else:
                    score += 1 + depth
            score += self._cognitive_for_node(ch, raw, depth + 1 if inc_nesting else depth)
        return score

    def _max_nesting(self, node: tree_sitter.Node, depth: int = 0) -> int:
        best = depth
        for ch in node.children:
            next_d = depth + 1 if ch.type in self.spec.nesting_nodes else depth
            best = max(best, self._max_nesting(ch, next_d))
        return best

    def _extract_calls(self, fn_node: tree_sitter.Node, caller_name: str, raw: bytes) -> List[Dict[str, Any]]:
        calls: List[Dict[str, Any]] = []
        seen: Set[Tuple[str, int]] = set()
        for n in self._iter_nodes(fn_node):
            if n.type in self.spec.call_nodes:
                callee = ""
                if self.spec.name == "java":
                    name_n = n.child_by_field_name("name") or n.child_by_field_name("type")
                    if name_n:
                        callee = self._text(name_n, raw)
                else:
                    fn_part = n.child_by_field_name("function") or n.child_by_field_name("constructor")
                    if fn_part:
                        callee = self._text(fn_part, raw).split("(")[0].strip()
                if callee and len(callee) <= 80:
                    line = n.start_point[0] + 1
                    key = (callee, line)
                    if key not in seen:
                        seen.add(key)
                        calls.append({"caller": caller_name, "callee": callee, "line": line})
        return calls

    def _analyze_functions(self, root: tree_sitter.Node, raw: bytes) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        functions: List[Dict[str, Any]] = []
        calls: List[Dict[str, Any]] = []

        for n in self._iter_nodes(root):
            if n.type in self.spec.function_nodes:
                name = self._node_name(n, raw)
                start_line = n.start_point[0] + 1
                end_line = n.end_point[0] + 1
                loc = max(1, end_line - start_line + 1)
                cc = self._cyclomatic_for_node(n, raw)
                cog = self._cognitive_for_node(n, raw)
                nest = self._max_nesting(n)
                params_node = n.child_by_field_name("parameters")
                param_count = len([c for c in params_node.named_children]) if params_node else 0

                functions.append({
                    "name": name,
                    "start_line": start_line,
                    "end_line": end_line,
                    "loc": loc,
                    "cyclomatic_complexity": cc,
                    "cognitive_complexity": cog,
                    "nesting_depth": nest,
                    "param_count": param_count,
                })
                calls.extend(self._extract_calls(n, name, raw))

        return functions, calls

    def _analyze_classes(
        self,
        root: tree_sitter.Node,
        raw: bytes,
        functions_detail: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        classes: List[Dict[str, Any]] = []
        for n in self._iter_nodes(root):
            if n.type in self.spec.class_nodes:
                name = self._node_name(n, raw)
                start_line = n.start_point[0] + 1
                end_line = n.end_point[0] + 1
                loc = max(1, end_line - start_line + 1)
                methods = [
                    fn for fn in functions_detail
                    if start_line <= fn["start_line"] <= end_line
                ]
                # Cohesion proxy: fraction of methods referencing `self.` or `this.`
                method_nodes = [ch for ch in self._iter_nodes(n) if ch.type in self.spec.function_nodes]
                if method_nodes:
                    self_refs = sum(
                        1 for mn in method_nodes
                        if ("self." in self._text(mn, raw) or "this." in self._text(mn, raw))
                    )
                    cohesion = round(self_refs / len(method_nodes), 3)
                else:
                    cohesion = 1.0

                classes.append({
                    "name": name,
                    "start_line": start_line,
                    "end_line": end_line,
                    "loc": loc,
                    "method_count": len(methods),
                    "cohesion": cohesion,
                })
        return classes

    def _detect_unused_imports(
        self,
        root: tree_sitter.Node,
        raw: bytes,
        imported_symbols: List[Tuple[str, str]],
    ) -> List[str]:
        if not imported_symbols:
            return []
        # Collect all identifiers outside import statements
        used_ids: Set[str] = set()

        def walk(n: tree_sitter.Node):
            if n.type in self.spec.import_nodes:
                return
            if n.type in ("identifier", "type_identifier"):
                used_ids.add(self._text(n, raw))
            for ch in n.children:
                walk(ch)

        walk(root)
        unused = []
        for sym, mod in imported_symbols:
            if sym and sym not in used_ids:
                unused.append(f"{sym} (from {mod})")
        return unused[:30]

    def _detect_dead_code(self, root: tree_sitter.Node, raw: bytes) -> List[Dict[str, Any]]:
        """Detect unreachable statements immediately following a terminator in the same block."""
        dead: List[Dict[str, Any]] = []
        for n in self._iter_nodes(root):
            if n.type in ("block", "statement_block", "compound_statement"):
                terminated = False
                for ch in n.named_children:
                    if terminated and ch.type not in ("comment", "function_definition", "class_declaration"):
                        dead.append({
                            "type": "unreachable_code",
                            "line": ch.start_point[0] + 1,
                            "snippet": self._text(ch, raw).splitlines()[0][:120],
                        })
                        break
                    if ch.type in self.spec.terminator_nodes:
                        terminated = True
        return dead[:20]

    def _compute_token_hashes(self, root: tree_sitter.Node, raw: bytes) -> List[str]:
        """Compute normalized 8-line token-type hashes for structural clone detection."""
        line_tokens: Dict[int, List[str]] = {}
        for n in self._iter_nodes(root):
            if n.child_count == 0 and n.type not in ("comment", "newline", "\n"):
                ln = n.start_point[0]
                tok = "ID" if n.type == "identifier" else n.type
                line_tokens.setdefault(ln, []).append(tok)

        sorted_lines = [
            " ".join(line_tokens[ln])
            for ln in sorted(line_tokens.keys())
            if len(line_tokens[ln]) >= 2
        ]
        WINDOW = 8
        hashes: List[str] = []
        for i in range(len(sorted_lines) - WINDOW + 1):
            block = "\n".join(sorted_lines[i:i + WINDOW])
            hashes.append(hashlib.md5(block.encode()).hexdigest())
        return hashes
