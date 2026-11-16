"""Opt-in Docker regressions; builds use synthetic secrets, never the local .env.

Run from platform/backend:
    SENTINELOPS_DOCKER_TESTS=1 python -m unittest discover -s tests -v
"""

import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import time
import unittest
from pathlib import Path
from uuid import uuid4

BACKEND = Path(__file__).resolve().parents[1]


@unittest.skipUnless(
    os.environ.get("SENTINELOPS_DOCKER_TESTS") == "1",
    "Set SENTINELOPS_DOCKER_TESTS=1 to build and inspect Docker images",
)
class DockerImageTests(unittest.TestCase):
    @classmethod
    def docker(cls, *args, input=None):
        result = subprocess.run(
            ["docker", *args],
            input=input,
            text=True,
            capture_output=True,
            check=False,
        )
        if result.returncode:
            raise AssertionError(
                f"Docker command failed: {' '.join(args)}\n"
                f"{result.stdout}\n{result.stderr}"
            )
        return result.stdout.strip()

    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix="sentinelops-image-test-")
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.context = Path(cls.temporary.name) / "context"
        cls.context.mkdir()
        for name in (
            "Dockerfile",
            ".dockerignore",
            "pyproject.toml",
            "uv.lock",
            "README.md",
        ):
            source = BACKEND / name
            if source.exists():
                shutil.copy2(source, cls.context / name)
        shutil.copytree(
            BACKEND / "src",
            cls.context / "src",
            ignore=shutil.ignore_patterns(
                ".env*", ".venv", ".aws", ".ssh", "__pycache__", "*.pyc"
            ),
        )

        cls.token = f"SENTINELOPS_SYNTHETIC_BUILD_SECRET_{uuid4().hex}"
        cls.excluded = (
            ".env",
            ".env.local",
            ".env.production",
            ".venv/pyvenv.cfg",
            ".venv/bin/uvicorn",
            ".aws/credentials",
            ".ssh/id_rsa",
            "secrets/token",
            "private.pem",
            "private.key",
            "build/output",
            "dist/output",
            ".pytest_cache/result",
            "__pycache__/old.pyc",
            "src/sentinelops/.env",
            "src/sentinelops/.venv/marker",
            "src/sentinelops/.aws/credentials",
            "src/sentinelops/private.key",
            "src/sentinelops/__pycache__/old.pyc",
        )
        for relative in cls.excluded:
            path = cls.context / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(cls.token)
        (cls.context / ".env.example").write_text("EXAMPLE_ONLY=replace-me\n")
        cls.suffix = uuid4().hex
        cls.image = f"sentinelops-backend-security:{cls.suffix}"
        cls.api_built = False

    @classmethod
    def remove_image(cls, image):
        cls.docker("image", "rm", image)

    @classmethod
    def build_api(cls):
        if not cls.api_built:
            cls.docker("build", "--tag", cls.image, str(cls.context))
            cls.api_built = True
            cls.addClassCleanup(cls.remove_image, cls.image)

    def test_build_context_excludes_local_files_but_retains_examples(self):
        image = f"sentinelops-backend-context:{self.suffix}"
        self.docker(
            "build",
            "--file",
            "-",
            "--tag",
            image,
            str(self.context),
            input="FROM scratch\nCOPY . /context/\n",
        )
        self.addCleanup(self.remove_image, image)
        container = self.docker("create", image, "/not-executed")
        self.addCleanup(self.docker, "rm", container)
        export = Path(self.temporary.name) / "context.tar"
        self.docker("export", "--output", str(export), container)
        with tarfile.open(export) as archive:
            names = {entry.name.removeprefix("./") for entry in archive}
            for relative in self.excluded:
                self.assertNotIn(f"context/{relative}", names, relative)
            self.assertEqual(
                archive.extractfile("context/.env.example").read(),
                b"EXAMPLE_ONLY=replace-me\n",
            )
            self.assertIn("context/src/sentinelops/main.py", names)
            self.assertIn("context/uv.lock", names)

    def test_image_layers_contain_no_synthetic_secret_or_host_environment(self):
        self.build_api()
        saved = Path(self.temporary.name) / "image.tar"
        self.docker("image", "save", "--output", str(saved), self.image)
        needle = self.token.encode()
        with tarfile.open(saved) as archive:
            manifest = json.load(archive.extractfile("manifest.json"))
            layers = {layer for image in manifest for layer in image["Layers"]}
            for entry in archive:
                if not entry.isfile():
                    continue
                stream = archive.extractfile(entry)
                if entry.name in layers:
                    # Scan each layer, including compressed layers and files later deleted.
                    with tarfile.open(fileobj=stream, mode="r|*") as layer:
                        for member in layer:
                            if member.isfile():
                                self.assert_stream_excludes(
                                    layer.extractfile(member), needle
                                )
                else:
                    self.assert_stream_excludes(stream, needle)

    def assert_stream_excludes(self, stream, needle):
        tail = b""
        while chunk := stream.read(1024 * 1024):
            content = tail + chunk
            self.assertNotIn(needle, content, "Synthetic sentinel found in saved image")
            tail = content[-len(needle) :]

    def test_api_runs_non_root_with_runtime_configuration(self):
        self.build_api()
        metadata = json.loads(self.docker("image", "inspect", self.image))[0]
        self.assertEqual(metadata["Config"]["User"], "10001:10001")
        runtime_probe = """
import json, os
from pathlib import Path
assert os.getuid() == 10001 and os.getgid() == 10001
assert os.environ['SENTINELOPS_RUNTIME_ONLY'] == 'injected-at-runtime'
assert not Path('/app/.env').exists()
assert not Path('/app/.venv/pyvenv.cfg').read_text().startswith('SENTINELOPS_SYNTHETIC')
assert not os.access('/app', os.W_OK)
home = Path.home() / 'permission-probe'
home.write_text('ok')
home.unlink()
import sentinelops.main
print(json.dumps({'uid': os.getuid(), 'application_imported': True}))
"""
        output = self.docker(
            "run",
            "--rm",
            "--env",
            "SENTINELOPS_RUNTIME_ONLY=injected-at-runtime",
            "--env",
            "DATABASE_URL=postgresql+asyncpg://test:test@127.0.0.1:5432/test",
            "--entrypoint",
            "python",
            self.image,
            "-c",
            runtime_probe,
        )
        self.assertTrue(json.loads(output)["application_imported"])
        self.assertFalse(
            any(
                item.startswith("SENTINELOPS_RUNTIME_ONLY=")
                for item in metadata["Config"]["Env"]
            )
        )
        # The normal CMD must start Uvicorn under that user, not just import Python.
        container = self.docker(
            "run",
            "--detach",
            "--env",
            "DATABASE_URL=postgresql+asyncpg://test:test@127.0.0.1:5432/test",
            self.image,
        )
        self.addCleanup(self.docker, "rm", "--force", container)
        health_probe = (
            "import json, urllib.request; "
            "assert json.load(urllib.request.urlopen('http://127.0.0.1:8000/health', "
            "timeout=2)) == {'status': 'ok'}"
        )
        for _ in range(30):
            check = subprocess.run(
                ["docker", "exec", container, "python", "-c", health_probe],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            if check.returncode == 0:
                break
            time.sleep(1)
        else:
            self.fail(f"API did not become healthy:\n{self.docker('logs', container)}")


if __name__ == "__main__":
    unittest.main()
