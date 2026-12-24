"""Check the exact two Windows archives. Run only in the RC checkout."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import zipfile
from assemble import ROOT, STEM, digest, verify_payload, validate_mascot_assets
from icon_verify import verify_pe_icon


def inventory(folder):
    return {f.relative_to(folder).as_posix(): digest(f)
            for f in folder.rglob("*") if f.is_file()}


def verify(check_devices=False):
    release = ROOT / "release-candidate"
    app = release / "WordCounter"
    zip_path = release / (STEM + ".zip")
    gui = release / (STEM + "-Unpack.exe")
    files = inventory(app)
    manifest = dict((name, value) for value, name in
                    (line.split("  ", 1) for line in (app / "MANIFEST.sha256").read_text(encoding="utf8").splitlines()))
    assert files == dict(manifest, **{"MANIFEST.sha256": digest(app / "MANIFEST.sha256")})
    assert not any(name.startswith(("settings.json", "self-test.", "wordcounter.log")) for name in files)
    print("Frozen modules:", verify_payload(app), "all external offline dependencies and model assets absent")
    source = ROOT / "assets/signal-icon.ico"
    mascot_names, mascot_source = validate_mascot_assets(ROOT / "assets")
    assert mascot_source["meow_present"]
    assert validate_mascot_assets(app / "assets")[1] == mascot_source
    assert (app / "_internal/winsound.pyd").is_file(), "Missing Windows sound playback module"
    print("Mascot assets verified:", mascot_source)
    for name in ("signal-icon.png", "signal-icon.ico") + mascot_names:
        assert files["assets/" + name] == digest(ROOT / "assets" / name)
    print("App PE icon frames:", verify_pe_icon(app / "WordCounter.exe", source))
    print("Unpack PE icon frames:", verify_pe_icon(gui, source))
    with zipfile.ZipFile(zip_path) as archive:
        assert len(archive.namelist()) == len(files)
        for name, expected in files.items():
            with archive.open("WordCounter/" + name) as stream:
                assert hashlib.file_digest(stream, "sha256").hexdigest() == expected, name
    print("ZIP and manifest:", len(files), "files verified", flush=True)
    system = Path(os.environ["SystemRoot"])
    csc = system / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    harness = ROOT / "work/CheckExtractor.exe"
    subprocess.run([csc, "/nologo", "/platform:x64", "/r:System.Windows.Forms.dll",
                    "/out:" + str(harness), ROOT / "packaging_rc/CheckExtractor.cs"], check=True)
    env = dict(os.environ, PATH=str(system/"System32") + ";" + str(system))
    for key in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV", "TCL_LIBRARY", "TK_LIBRARY"):
        env.pop(key, None)
    with tempfile.TemporaryDirectory(prefix="WordCounter RC ") as temp:
        dest = Path(temp) / "Перенесено 例"
        dest.mkdir()
        subprocess.run([harness, gui, dest], cwd=system, env=env, check=True, timeout=120)
        moved = dest / "WordCounter"
        assert inventory(moved) == files
        print("All extracted files match", app.drive, "->", moved.drive, flush=True)
        for run in range(2):
            report_file = moved / "self-test.json"
            assert not report_file.exists()
            probe_env = dict(env)
            probe_env.pop("WC_RC_CHECK_DEVICES", None)
            if run == 1 and check_devices:
                probe_env["WC_RC_CHECK_DEVICES"] = "1"
            proc = subprocess.run([moved / "WordCounter.exe", "--self-test"], cwd=system, env=probe_env,
                                  timeout=210, creationflags=subprocess.CREATE_NO_WINDOW)
            report = json.loads((moved / "self-test.json").read_text())
            print(report)
            assert proc.returncode == 0 and report["ok"]
            assert report["icon"] and report["no_offline_runtime"] and report["network_guard"] and report["bundled_flac"]
            assert report["mock_google_languages"] == ["uk-UA", "ru-RU", "en-US"]
            if run == 1 and check_devices:
                assert report["endpoint_count_match"] and report["streams_opened"] == 0
                assert report["active_endpoint_count"] == report["listed_endpoint_count"]
            else:
                assert "active_endpoint_count" not in report
            assert not (moved / "settings.json").exists()
            assert not (moved / "wordcounter.log").exists()
            report_file.unlink()
            assert inventory(moved) == files
    print("Verified", sum((app / f).stat().st_size for f in files), "bytes")
    artifacts = [gui, zip_path, app / "WordCounter.exe", app / "MANIFEST.sha256"]
    sums = "".join(digest(f) + "  " + f.relative_to(release).as_posix() + "\n" for f in artifacts)
    (release / "SHA256SUMS.txt").write_text(sums, encoding="ascii", newline="\n")
    print(sums)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check-devices", action="store_true",
                        help="Opt in to read-only Windows endpoint metadata check")
    verify(check_devices=parser.parse_args().check_devices)
