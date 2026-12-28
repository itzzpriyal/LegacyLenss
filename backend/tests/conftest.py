import io
import os
import time
import zipfile
import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("DATABASE_URL", "sqlite:///./test_legacylens.db")
os.environ.setdefault("RATE_LIMIT_DEFAULT", "1000/minute")

from app.main import app  # noqa: E402
from app.database import Base, engine  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def setup_test_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield
    engine.dispose()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()
    if os.path.exists("test_legacylens.db"):
        try:
            os.remove("test_legacylens.db")
        except OSError:
            pass


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def make_fixture_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "repo/utils.py",
            "import os\nimport json\n\ndef helper(x):\n    if x > 0:\n        return x * 2\n    return 0\n",
        )
        zf.writestr(
            "repo/service.py",
            (
                "from utils import helper\n\n"
                "API_KEY = 'sk-testsecretkey1234567890abcdef'\n"
                "def process(items):\n"
                "    total = 0\n"
                "    for item in items:\n"
                "        if item > 10:\n"
                "            total += helper(item)\n"
                "    return total\n"
                "    unreachable = 1\n"
            ),
        )
        zf.writestr(
            "repo/app.ts",
            (
                "import { compute } from './math';\n"
                "export function runApp(n: number): number {\n"
                "  if (n < 0) { return 0; }\n"
                "  return compute(n);\n"
                "}\n"
            ),
        )
        zf.writestr(
            "repo/math.ts",
            "export function compute(x: number): number { return x + 1; }\n",
        )
        zf.writestr(
            "repo/Main.java",
            (
                "public class Main {\n"
                "  public int calc(int a) {\n"
                "    if (a > 0) { return a; }\n"
                "    return 0;\n"
                "  }\n"
                "}\n"
            ),
        )
    return buf.getvalue()
