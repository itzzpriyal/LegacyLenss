import tempfile
import os
from app.services.parsers import get_parser
from app.services.security_engine import scan_file_security
from app.services.llm_eval import run_llm_evaluation


def test_treesitter_python_metrics_and_dead_code():
    with tempfile.TemporaryDirectory() as tmp:
        fp = os.path.join(tmp, "sample.py")
        with open(fp, "w", encoding="utf-8") as f:
            f.write(
                "import sys\nimport unused_mod\n\n"
                "def complex_fn(a, b):\n"
                "    if a > 0:\n"
                "        for i in range(b):\n"
                "            if i % 2 == 0:\n"
                "                return i\n"
                "    return 0\n"
                "    after_return = 42\n"
            )
        parser = get_parser(".py")
        assert parser is not None
        fv = parser.parse(fp, tmp)
        assert fv.language == "python"
        assert fv.num_functions == 1
        assert fv.cyclomatic_complexity >= 4.0
        assert fv.cognitive_complexity >= 4.0
        assert fv.max_nesting_depth >= 3
        assert any("unused_mod" in u for u in fv.unused_imports)
        assert len(fv.dead_code) >= 1


def test_treesitter_typescript_and_java():
    with tempfile.TemporaryDirectory() as tmp:
        ts_fp = os.path.join(tmp, "handler.ts")
        with open(ts_fp, "w", encoding="utf-8") as f:
            f.write(
                "import { db } from './db';\n"
                "export class OrderHandler {\n"
                "  handle(x: number): number {\n"
                "    if (x > 5) { return this.helper(x); }\n"
                "    return 0;\n"
                "  }\n"
                "  helper(v: number): number { return v * 2; }\n"
                "}\n"
            )
        ts_fv = get_parser(".ts").parse(ts_fp, tmp)
        assert ts_fv.language == "typescript"
        assert ts_fv.num_classes == 1
        assert ts_fv.num_functions == 2
        assert len(ts_fv.calls) >= 1

        java_fp = os.path.join(tmp, "App.java")
        with open(java_fp, "w", encoding="utf-8") as f:
            f.write("public class App { public int run(int n) { return n > 0 ? n : 0; } }\n")
        j_fv = get_parser(".java").parse(java_fp, tmp)
        assert j_fv.language == "java"
        assert j_fv.num_classes == 1
        assert j_fv.num_functions == 1


def test_security_scanner_detects_cwe_findings():
    code = (
        'password = "supersecretpassword123"\n'
        'cursor.execute("SELECT * FROM users WHERE id = " + user_id)\n'
        'os.system("ls " + cmd)\n'
    )
    findings = scan_file_security("vuln.py", code)
    types = {f[0] for f in findings}
    cwes = {f[5] for f in findings}
    assert "hardcoded_secret" in types
    assert "sql_injection" in types
    assert "command_injection" in types
    assert "CWE-89" in cwes
    assert "CWE-78" in cwes


def test_llm_evaluation_golden_suite():
    report = run_llm_evaluation()
    assert report["cases_evaluated"] == 3
    assert report["schema_valid_rate"] == 1.0
    assert report["avg_correctness"] >= 0.8
    assert report["avg_groundedness"] >= 0.7
