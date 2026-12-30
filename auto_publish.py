"""
HyperDM Automated Verify & Push-to-GitHub Pipeline.
Runs syntax checks (Python + JS), syncs Extension package, runs the full 8-category
automated test suite, and ONLY if 100% pass, commits and pushes cleanly to GitHub.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime
import py_compile
import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def run_cmd(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        cmd,
        cwd=str(BASE_DIR),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if check and proc.returncode != 0:
        out = (proc.stdout + "\n" + proc.stderr).strip()
        raise RuntimeError(f"Lệnh thất bại ({' '.join(cmd)}):\n{out}")
    return proc


def step_python_syntax() -> None:
    print("1/5 Kiểm tra cú pháp Python...")
    py_files = [
        BASE_DIR / "launch_desktop.py",
        BASE_DIR / "desktop_window.py",
        BASE_DIR / "auto_publish.py",
        BASE_DIR / "hyperdm_tray.py",
        BASE_DIR / "guard_overlay.py",
        BASE_DIR / "note_widget.py",
        BASE_DIR / "build_exe.py",
    ] + sorted((BASE_DIR / "backend").glob("*.py"))
    for pf in py_files:
        if pf.exists():
            py_compile.compile(str(pf), doraise=True)
    print(f"    OK ({len(py_files)} tệp Python hợp lệ)")


def step_js_syntax() -> None:
    print("2/5 Kiểm tra cú pháp JavaScript (Extension + Frontend)...")
    js_files = [
        "browser_extension/formats.js",
        "browser_extension/background.js",
        "browser_extension/content.js",
        "browser_extension/translator.js",
        "browser_extension/safeguard.js",
        "browser_extension/adblock.js",
        "browser_extension/blocked.js",
        "browser_extension/page_sniffer.js",
        "browser_extension/popup.js",
        "frontend/app.js",
        "frontend/toolkit.js",
    ]
    for jf in js_files:
        run_cmd(["node", "--check", jf])
    print(f"    OK ({len(js_files)} tệp JS hợp lệ)")


def step_sync_extension() -> dict:
    print("3/5 Đồng bộ phiên bản & đóng gói Extension...")
    from backend.sync_manager import SyncManager

    sm = SyncManager()
    sm.refresh(repackage_if_needed=True, force_repackage=True)
    st = sm.status(include_catalog=False)
    print(f"    OK (App v{st['app_version']} | Ext v{st['extension_version']} | Build {st['build_id']})")
    return st


def step_full_test_suite() -> None:
    print("4/5 Chạy bộ kiểm thử tự động 11 hạng mục (HTTP đa luồng, MXH, Video/Audio/Ảnh/Text/ZIP, Ảnh & QR, Chống nhìn trộm, Dịch & Giọng AI, Extension)...")
    from backend.test_suite import run_all_tests

    report = asyncio.run(run_all_tests())
    for r in report["results"]:
        mark = "PASS" if r["passed"] else "FAIL"
        print(f"    [{mark}] {r['name']} ({r['duration_ms']} ms)")
        if not r["passed"]:
            print(f"           ERROR: {r['error']}")
    if report["failed"] > 0:
        raise RuntimeError(f"Có {report['failed']}/{report['total']} bài test thất bại — hủy đẩy lên GitHub!")
    print(f"    OK ({report['passed']}/{report['total']} bài test đạt trong {report['duration_ms']} ms)")


def step_git_publish(sync_status: dict, custom_msg: str | None, dry_run: bool) -> None:
    print("5/5 Kiểm tra Git & đẩy tự động lên GitHub...")
    if not (BASE_DIR / ".git").exists():
        raise RuntimeError("Thư mục chưa khởi tạo Git (.git không tồn tại).")

    run_cmd(["git", "add", "-A"])
    diff_proc = run_cmd(["git", "diff", "--cached", "--stat"], check=False)
    has_changes = bool(diff_proc.stdout.strip())

    if has_changes:
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        msg = custom_msg or (
            f"chore(auto-publish): HyperDM v{sync_status['app_version']} "
            f"(Ext v{sync_status['extension_version']}) [{now_str}]"
        )
        print(f"    Thay đổi sẽ commit:\n{diff_proc.stdout.strip()}")
        if dry_run:
            print(f"    [DRY-RUN] Bỏ qua commit & push (message dự kiến: {msg})")
            return
        run_cmd(["git", "commit", "-m", msg])
        print(f"    Đã commit: {msg}")
    else:
        print("    Không có thay đổi mới cần commit — kiểm tra đồng bộ lên remote...")
        if dry_run:
            return

    rem = run_cmd(["git", "remote", "get-url", "origin"], check=False)
    if rem.returncode != 0 or not rem.stdout.strip():
        raise RuntimeError("Chưa cấu hình remote 'origin' trỏ tới GitHub.")

    branch_proc = run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"])
    branch = branch_proc.stdout.strip() or "main"
    push_proc = run_cmd(["git", "push", "-u", "origin", branch])
    print(f"    ĐÃ ĐẨY THÀNH CÔNG lên {rem.stdout.strip()} (nhánh {branch})!")
    if push_proc.stderr.strip():
        print(f"    {push_proc.stderr.strip()}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Tự động kiểm tra toàn bộ HyperDM và đẩy lên GitHub.")
    parser.add_argument("-m", "--message", default=None, help="Nội dung commit tùy chỉnh")
    parser.add_argument("--dry-run", action="store_true", help="Chỉ chạy kiểm tra, không commit/push")
    args = parser.parse_args()

    try:
        step_python_syntax()
        step_js_syntax()
        st = step_sync_extension()
        step_full_test_suite()
        step_git_publish(st, custom_msg=args.message, dry_run=args.dry_run)
        print("\n=== HOÀN TẤT TỰ ĐỘNG KIỂM TRA & ĐẨY GITHUB THÀNH CÔNG ===")
        return 0
    except Exception as exc:
        print(f"\n[LỖI] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
