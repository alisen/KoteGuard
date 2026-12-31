"""Install each release artifact in its own venv and run offline E2E smoke tests."""

from __future__ import annotations

import os
import subprocess
import tempfile
import tomllib
import venv
from pathlib import Path


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    version = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"][
        "version"
    ]
    dist = root / "dist"
    artifacts = [*sorted(dist.glob("koteguard-*.whl")), *sorted(dist.glob("koteguard-*.tar.gz"))]
    if len(artifacts) != 2 or not any(p.suffix == ".whl" for p in artifacts):
        raise SystemExit("Expected exactly one wheel and one source distribution.")

    for artifact in artifacts:
        print(f"Testing installed {artifact.name}", flush=True)
        with tempfile.TemporaryDirectory(prefix="koteguard-artifact-") as directory:
            scratch = Path(directory)
            env_dir = scratch / "venv"
            venv.EnvBuilder(with_pip=True).create(env_dir)
            python = env_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            env = os.environ.copy()
            env.pop("PYTHONPATH", None)
            for name in (
                "GITHUB_TOKEN",
                "GH_TOKEN",
                "OPENAI_API_KEY",
                "ANTHROPIC_API_KEY",
                "GOOGLE_API_KEY",
                "GEMINI_API_KEY",
            ):
                env.pop(name, None)
            for name in list(env):
                if name.startswith("COPILOT_"):
                    env.pop(name)
            subprocess.run(
                [
                    str(python),
                    "-m",
                    "pip",
                    "install",
                    "--no-input",
                    "--disable-pip-version-check",
                    "-c",
                    str(root / "constraints.txt"),
                    str(artifact),
                ],
                cwd=scratch,
                env=env,
                check=True,
                timeout=300,
            )
            subprocess.run(
                [str(python), str(root / "tests/e2e_installed.py"), "--expected-version", version],
                cwd=scratch,
                env=env,
                check=True,
                timeout=240,
            )
            recovery = [str(python), str(root / "tests/e2e_recovery.py")]
            if os.name == "posix":
                recovery.append("--posix-barriers")
            subprocess.run(recovery, cwd=scratch, env=env, check=True, timeout=240)
            for platform in ("android", "ios"):
                subprocess.run(
                    [str(python), str(root / "tests/e2e_mobile.py"), platform, "--fixture-only"],
                    cwd=scratch,
                    env=env,
                    check=True,
                    timeout=120,
                )
            subprocess.run(
                [str(python), str(root / "tests/e2e_live_copilot.py"), "--fixture-only"],
                cwd=scratch,
                env=env,
                check=True,
                timeout=120,
            )


if __name__ == "__main__":
    main()
