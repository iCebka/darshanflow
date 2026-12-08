"""Launcher tests using real dynamic loading and GNU time, not a Darshan runtime.

Run from the repository root: python3 -m unittest discover -s tests -v
A simulated srun exercises task metadata without requiring a Slurm cluster.
"""
import json
from contextlib import redirect_stdout
from datetime import datetime
from io import StringIO
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import yaml

from darshanflow import DarshanFlowError
from darshanflow.builder import build_campaign, bundle_path, _compute_build_id
from darshanflow.runner import run_campaign


REPO = Path(__file__).resolve().parents[1]


def read_fields(path):
    return dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line)


class BuildTimestampTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / ".darshanflow").mkdir()
        (self.root / ".darshanflow/manifest.json").write_text("{}")
        cfg = yaml.safe_load((REPO / "example-schema1.yaml").read_text())
        cfg["darshan"] = {"enabled": False}
        for target in ("local", "slurm"):
            cfg["execution"][target]["enabled"] = True
        self.source = yaml.safe_dump(cfg).encode()
        (self.root / "campaign.yaml").write_bytes(self.source)

    def build_at(self, seconds, target="all"):
        with patch("darshanflow.builder.datetime") as clock, redirect_stdout(StringIO()):
            clock.now.return_value = datetime(2026, 12, 8, 3, 30, seconds)
            build_campaign(self.root, target)
        return bundle_path(self.root)

    def test_timestamp_and_rebuild_reuse(self):
        first = self.build_at(1, "local")
        self.assertEqual(first.name, f"build-20261208_033001-{_compute_build_id(self.source)}")
        self.assertIn(f"# Build: {first.name}", (first / "local.sh").read_text())
        second = self.build_at(2, "slurm")
        self.assertEqual(first, second)
        self.assertTrue((second / "local.sh").is_file())
        self.assertTrue((second / "slurm.sh").is_file())
        self.assertEqual(list((self.root / "launchers").iterdir()), [first])

    def test_dispatch_matches_hash_not_latest_timestamp(self):
        first = self.build_at(1)
        (self.root / "campaign.yaml").write_bytes(self.source + b"# changed\n")
        second = self.build_at(2)
        self.assertNotEqual(first, second)
        (self.root / "campaign.yaml").write_bytes(self.source)
        for target in ("local", "slurm"):
            output = StringIO()
            with redirect_stdout(output):
                run_campaign(self.root, target, dry_run=True)
            self.assertIn(str(first / f"{target}.sh"), output.getvalue())
            self.assertNotIn(second.name, output.getvalue())
        self.assertTrue(second.is_dir())
        self.assertFalse((self.root / "runs").exists())

    def test_old_bundle_preserved_and_rebuild_required(self):
        with patch("darshanflow.builder.BUILD_FORMAT_VERSION", "2"):
            old = self.root / "launchers" / f"build-{_compute_build_id(self.source)}"
        old.mkdir(parents=True)
        (old / "campaign.yaml").write_bytes(self.source)
        (old / "local.sh").write_text("# old launcher\n")
        with self.assertRaisesRegex(DarshanFlowError, "no build bundle matches"):
            run_campaign(self.root, "local", dry_run=True)
        self.assertEqual(list(old.parent.iterdir()), [old])
        new = self.build_at(1, "local")
        self.assertNotEqual(old, new)
        self.assertEqual((old / "local.sh").read_text(), "# old launcher\n")
        with redirect_stdout(StringIO()):
            run_campaign(self.root, "local", dry_run=True)


@unittest.skipUnless(shutil.which("gcc") and Path("/usr/bin/time").is_file(),
                     "requires gcc and GNU time on Linux")
class LauncherTimingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.base = Path(cls.temp.name)
        source = cls.base / "probe.c"
        # The constructor is invoked for each process actually loading the library.
        source.write_text(r'''
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
__attribute__((constructor)) static void probe(void) {
    const char *path = getenv("PROBE_FILE");
    if (!path) return;
    char name[512];
    ssize_t n = readlink("/proc/self/exe", name, sizeof(name)-1);
    if (n < 0) return;
    name[n] = '\0';
    FILE *f = fopen(path, "a");
    if (f) { fprintf(f, "%s\n", name); fclose(f); }
}
''')
        cls.darshan = cls.base / "libdarshan-probe.so"
        subprocess.run(["gcc", "-shared", "-fPIC", str(source), "-o", str(cls.darshan)], check=True)
        cls.alias = cls.base / "aliased-runtime.so"
        cls.alias.symlink_to(cls.darshan)
        cls.other = cls.base / "libother.so"
        source.write_text("int other_probe(void) { return 1; }\n")
        subprocess.run(["gcc", "-shared", "-fPIC", str(source), "-o", str(cls.other)], check=True)
        cls.bin = cls.base / "bin"
        cls.bin.mkdir()
        fake = cls.bin / "srun"
        fake.write_text('''#!/bin/bash
# Verify that the scheduler process itself did not receive the Darshan runtime.
case "$LD_PRELOAD" in *libdarshan*|*aliased-runtime*) exit 88 ;; esac
while [[ "$1" == --* ]]; do shift; done
export SLURM_JOB_ID=12345 SLURM_STEP_ID=7
exec "$@"
''')
        fake.chmod(0o755)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def run_case(self, mode, target="local", sweep=False, failure=False, inherited=False,
                 external=False, spooled=False):
        root = Path(tempfile.mkdtemp(prefix="campaign space ", dir=self.base))
        (root / ".darshanflow").mkdir()
        (root / ".darshanflow/manifest.json").write_text('{}')
        (root / "scripts").mkdir()
        (root / "scripts/train.py").write_text('''import json, os, sys
from pathlib import Path
print(json.dumps({"argv": sys.argv[1:], "preload": os.environ.get("LD_PRELOAD"),
                  "darshan": {k: v for k, v in os.environ.items() if k.startswith(("DARSHAN_", "DXT_"))},
                  "maps": Path("/proc/self/maps").read_text()}))
sys.exit(7 if "--fail" in sys.argv else 0)
''')
        config = yaml.safe_load((REPO / "example-schema1.yaml").read_text())
        config["experiment"] = {"no_eager": True, "no_shuffle": True, "batch_size": 64,
                                "batches_in_memory": 16, "epochs": 1, "fail": failure}
        config["sweep"] = {"num_workers": [1, 2]} if sweep else {}
        config["environment"]["sanity_imports"] = ["json"]
        config["environment"]["setup"][target] = [
            f'export LD_PRELOAD="{self.alias}:{self.other}"',
            'export DARSHAN_DISABLE=1 DARSHAN_MOD_ENABLE=DXT_POSIX DXT_ENABLE_IO_TRACE=1',
            'export DARSHAN_LOGPATH=/unwanted-path DXT_SMALL_IO_TRIGGER=0.9',
        ]
        if mode == "baseline":
            config["darshan"] = {"enabled": False}
        else:
            config["darshan"]["library"] = str(self.darshan)
            config["darshan"]["dxt"] = mode == "dxt"
            if external:
                config["darshan"]["config"] = {"mode": "external", "path": "outside.conf"}
                (root / "outside.conf").write_text("# external\n")
        (root / "campaign.yaml").write_text(yaml.safe_dump(config))
        build_campaign(root)
        bundle = bundle_path(root)
        for launcher in bundle.glob("*.sh"):
            subprocess.run(["bash", "-n", str(launcher)], check=True)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("DARSHAN_", "DXT_", "SLURM_"))}
        env.pop("LD_PRELOAD", None)
        env["PATH"] = str(self.bin) + ":" + env["PATH"]
        probe = root / "probe.txt"
        env["PROBE_FILE"] = str(probe)
        if inherited:
            env.update(LD_PRELOAD=f"{self.darshan} {self.other}", DARSHAN_DISABLE="1",
                       DXT_ENABLE_IO_TRACE="1")
        launcher = bundle / f"{target}.sh"
        launch_path = launcher
        if spooled:
            spool = root / "spool"
            spool.mkdir()
            launch_path = spool / "slurm_script"
            shutil.copyfile(launcher, launch_path)
        result = subprocess.run(["bash", str(launch_path)], env=env, text=True,
                                capture_output=True, cwd=self.base)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        run, = (root / "runs").iterdir()
        self.assertEqual((run / "launcher.sh").read_bytes(), launcher.read_bytes())
        self.assertEqual((run / "config.yaml").read_bytes(), (root / "campaign.yaml").read_bytes())
        cases = ["workers_1", "workers_2"] if sweep else ["run"]
        for case in cases:
            data = json.loads((run / "logs" / f"{case}.txt").read_text())
            self.assertIn(str(self.other), data["preload"])
            self.assertIn(str(self.other), data["maps"])
            self.assertIn("--no-eager", data["argv"])
            self.assertIn("--batches-in-memory", data["argv"])
            self.assertEqual("--num-workers" in data["argv"], sweep)
            self.assertEqual(str(self.darshan) in data["maps"], mode != "baseline")
            if mode == "baseline":
                self.assertEqual(data["darshan"], {})
                self.assertFalse((run / "darshan_logs").exists())
                self.assertFalse((run / "darshan_env.conf").exists())
            else:
                darshan = data["darshan"]
                self.assertNotIn("DARSHAN_DISABLE", darshan)
                self.assertNotIn("DARSHAN_MOD_ENABLE", darshan)
                self.assertNotIn("DXT_SMALL_IO_TRIGGER", darshan)
                self.assertEqual(darshan.get("DXT_ENABLE_IO_TRACE"), "1" if mode == "dxt" else None)
                self.assertEqual(darshan["DARSHAN_ENABLE_NONMPI"], "1")
                self.assertEqual(Path(darshan["DARSHAN_LOGPATH"]), run / "darshan_logs" / case)
                if external:
                    self.assertEqual(Path(darshan["DARSHAN_CONFIG_PATH"]), root / "outside.conf")
                    self.assertFalse((run / "darshan_env.conf").exists())
                else:
                    self.assertEqual(Path(darshan["DARSHAN_CONFIG_PATH"]), run / "darshan_env.conf")
                    directive = "MOD_ENABLE" if mode == "dxt" else "MOD_DISABLE"
                    self.assertIn(f"{directive}     ", (run / "darshan_env.conf").read_text())
            timing = read_fields(run / "timings" / f"{case}.txt")
            self.assertEqual(set(timing), {"elapsed_s", "user_s", "system_s", "max_rss_kb", "exit_code"})
            self.assertGreaterEqual(float(timing["elapsed_s"]), 0)
            self.assertEqual(timing["exit_code"], "7" if failure else "0")
            execution = read_fields(run / "timings" / f"{case}.execution.txt")
            self.assertEqual(execution["backend"], target)
            self.assertTrue(execution["hostname"])
            self.assertEqual(execution["job_id"], "12345" if target == "slurm" else "")
            self.assertEqual(execution["step_id"], "7" if target == "slurm" else "")
        # If inherited, Bash itself may already have mapped Darshan at launch.
        # After cleanup, only instrumented Python workloads should load it.
        observed = probe.read_text().splitlines() if probe.exists() else []
        self.assertEqual(sum("python" in Path(x).name for x in observed), len(cases) if mode != "baseline" else 0)
        helpers = [Path(x).name for x in observed if "python" not in Path(x).name]
        self.assertEqual(helpers, ["bash"] if inherited else [])
        self.assertIn("Test Complete.", result.stdout)

    def test_local_modes(self):
        for mode in ("baseline", "darshan", "dxt"):
            with self.subTest(mode=mode):
                self.run_case(mode, inherited=True)

    def test_slurm_modes_and_spool_provenance(self):
        for mode in ("baseline", "darshan", "dxt"):
            with self.subTest(mode=mode):
                self.run_case(mode, "slurm", spooled=True)

    def test_sweep(self):
        self.run_case("dxt", sweep=True)

    def test_failure_policy_unchanged(self):
        self.run_case("baseline", failure=True)

    def test_external_config_unchanged(self):
        self.run_case("darshan", external=True)

    def test_builder_identity_changes(self):
        with patch("darshanflow.builder.BUILD_FORMAT_VERSION", "1"):
            old = _compute_build_id(b"campaign")
        self.assertNotEqual(old, _compute_build_id(b"campaign"))


if __name__ == "__main__":
    unittest.main()
