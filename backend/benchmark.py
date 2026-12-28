"""
Reproducible Benchmarking Suite for LegacyLens.

Measures:
  - Repository analysis latency & throughput (files/sec) across repo sizes
  - API endpoint latency (p50, p95, p99)
  - Peak RSS memory delta
  - LLM evaluation suite metrics
"""
import io
import os
import statistics
import tempfile
import time
import zipfile
import psutil

os.environ.setdefault("DATABASE_URL", "sqlite:///./bench_legacylens.db")
os.environ.setdefault("RATE_LIMIT_DEFAULT", "10000/minute")

from fastapi.testclient import TestClient  # noqa: E402
from app.database import Base, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.services.analysis_service import collect_source_files  # noqa: E402
from app.services.parsers import get_parser  # noqa: E402
from app.services.llm_eval import run_llm_evaluation  # noqa: E402


def _generate_synthetic_repo(root: str, num_files: int) -> None:
    os.makedirs(root, exist_ok=True)
    for i in range(num_files):
        ext = ".py" if i % 2 == 0 else ".ts"
        fp = os.path.join(root, f"module_{i}{ext}")
        with open(fp, "w", encoding="utf-8") as f:
            if ext == ".py":
                f.write(
                    f"import os\ndef compute_{i}(n):\n"
                    f"    total = 0\n    for k in range(n):\n"
                    f"        if k % 2 == 0:\n            total += k\n"
                    f"    return total\n"
                )
            else:
                f.write(
                    f"export function compute_{i}(n: number): number {{\n"
                    f"  let t = 0;\n  for (let k = 0; k < n; k++) {{ if (k % 2 === 0) t += k; }}\n"
                    f"  return t;\n}}\n"
                )


def benchmark_parser_scalability():
    print("\n=== 1. Tree-sitter Static Analysis Throughput ===")
    proc = psutil.Process(os.getpid())
    for count in (10, 50, 100):
        with tempfile.TemporaryDirectory() as tmp:
            _generate_synthetic_repo(tmp, count)
            files = collect_source_files(tmp)
            mem_before = proc.memory_info().rss / (1024 * 1024)
            t0 = time.perf_counter()
            for fp in files:
                p = get_parser(os.path.splitext(fp)[1])
                p.parse(fp, tmp)
            elapsed = time.perf_counter() - t0
            mem_after = proc.memory_info().rss / (1024 * 1024)
            fps = count / max(elapsed, 1e-6)
            print(
                f"Files={count:3d} | Latency={elapsed:.3f}s | "
                f"Throughput={fps:.1f} files/s | RSS_Delta={mem_after - mem_before:+.2f} MB"
            )


def benchmark_api_latencies():
    print("\n=== 2. API Response Latency (p50 / p95 / p99) ===")
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)

    with TestClient(app) as client:
        reg = client.post("/api/auth/register", json={"email": "bench@example.com", "password": "password123"})
        token = reg.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            for i in range(15):
                zf.writestr(f"src/mod_{i}.py", f"def fn_{i}(x):\n    return x + {i}\n")

        up = client.post(
            "/api/projects/upload",
            headers=headers,
            files={"file": ("bench.zip", buf.getvalue(), "application/zip")},
        )
        pid = up.json()["id"]
        for _ in range(50):
            if client.get(f"/api/projects/{pid}", headers=headers).json()["status"] == "complete":
                break
            time.sleep(0.1)

        latencies = []
        for _ in range(50):
            t0 = time.perf_counter()
            r = client.get(f"/api/projects/{pid}/dashboard", headers=headers)
            assert r.status_code == 200
            latencies.append((time.perf_counter() - t0) * 1000)

        latencies.sort()
        p50 = statistics.median(latencies)
        p95 = latencies[int(0.95 * len(latencies)) - 1]
        p99 = latencies[int(0.99 * len(latencies)) - 1]
        print(f"GET /dashboard (n=50) | p50={p50:.2f}ms | p95={p95:.2f}ms | p99={p99:.2f}ms")

    Base.metadata.drop_all(bind=engine)
    engine.dispose()
    if os.path.exists("bench_legacylens.db"):
        try:
            os.remove("bench_legacylens.db")
        except OSError:
            pass


def benchmark_llm_eval():
    print("\n=== 3. LLM Evaluation Framework (Golden Dataset) ===")
    res = run_llm_evaluation()
    print(res)


if __name__ == "__main__":
    benchmark_parser_scalability()
    benchmark_api_latencies()
    benchmark_llm_eval()
