#!/usr/bin/env python3
"""Быстрый помощник для проверки MR через glab API.

Команды:
  review  <host> <project> <mr> [path...]  — сводка и дифф за один вызов
  summary <host> <project> <mr>            — кэширует MR и печатает ветки/файлы
  diff    <host> <project> <mr> [path...]  — печатает дифф с номерами новых строк
  get     <host> <project> <mr> <path...>  — скачивает изменённые файлы (параллельно)
  file    <host> <project> <mr> <path...>  — скачивает любой файл из ветки MR
  local   <host> <project>                 — находит локальный клон проекта/модуля
  lint    <host> <project> <mr> <path...>  — скачивает и проверяет синтаксис PHP/JS
"""
import argparse
import base64
import configparser
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

CACHE_DIR = "/tmp/kilo"
HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def die(msg):
    print(msg, file=sys.stderr)
    sys.exit(1)


def run(cmd):
    proc = subprocess.run(cmd, capture_output=True, text=True)
    return proc.returncode, proc.stdout, proc.stderr


def glab_api(host, endpoint):
    code, out, err = run(["glab", "api", "--hostname", host, endpoint])
    if code != 0:
        die((err or out).strip() or "glab api вернул ошибку")
    return out


def project_key(host, project):
    return hashlib.sha1(f"{host}/{project}".encode("utf-8")).hexdigest()[:10]


def mr_json_path(host, project, mr):
    return os.path.join(CACHE_DIR, f"mr{mr}_{project_key(host, project)}.json")


def load_mr(host, project, mr, refresh=False):
    os.makedirs(CACHE_DIR, exist_ok=True)
    path = mr_json_path(host, project, mr)
    if refresh or not os.path.exists(path) or os.path.getsize(path) == 0:
        enc = urllib.parse.quote(project, safe="")
        out = glab_api(host, f"projects/{enc}/merge_requests/{mr}/changes")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(out)
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception as exc:
        die(f"Не удалось разобрать {path}: {exc}")


def changed_files(mr_data):
    return [c for c in mr_data.get("changes", []) if not c.get("deleted_file")]


def select_changes(mr_data, paths):
    changes = mr_data.get("changes", [])
    if not paths:
        return changes
    wanted = set(paths)
    selected = [c for c in changes if c.get("new_path") in wanted or c.get("new_path") in paths]
    found = {c.get("new_path") for c in selected}
    missing = [p for p in paths if p not in found]
    if missing:
        print("Нет в MR: " + ", ".join(missing), file=sys.stderr)
    return selected


def print_annotated_diff(path, diff):
    print("=" * 80)
    print(f"FILE: {path}")
    print("=" * 80)
    new_line = None
    for line in diff.splitlines():
        match = HUNK_RE.match(line)
        if match:
            new_line = int(match.group(1))
            print(line)
            continue
        if new_line is None:
            print(line)
            continue
        if line.startswith("+++") or line.startswith("---"):
            print(line)
        elif line.startswith("+"):
            print(f"+ {new_line:4d} | {line[1:]}")
            new_line += 1
        elif line.startswith("-"):
            print(f"-      | {line[1:]}")
        elif line.startswith("\\"):
            print(line)
        else:
            text = line[1:] if line.startswith(" ") else line
            print(f"  {new_line:4d} | {text}")
            new_line += 1


def normalize_git_url(url):
    url = (url or "").strip()
    if not url:
        return None
    if url.startswith("git@") and ":" in url:
        host_part, path_part = url[4:].split(":", 1)
    elif "://" in url:
        parsed = urllib.parse.urlparse(url)
        host_part = parsed.hostname or ""
        path_part = parsed.path.lstrip("/")
    else:
        return None
    if path_part.endswith(".git"):
        path_part = path_part[:-4]
    path_part = path_part.strip("/")
    if not host_part or not path_part:
        return None
    return host_part.lower(), path_part.lower()


def find_local_repo(host, project, root=None):
    if root:
        repo_root = os.path.abspath(root)
    else:
        code, out, _ = run(["git", "rev-parse", "--show-toplevel"])
        repo_root = out.strip() if code == 0 and out.strip() else os.getcwd()

    wanted = (host.lower(), project.strip("/").lower())

    code, url, _ = run(["git", "-C", repo_root, "remote", "get-url", "origin"])
    if code == 0 and normalize_git_url(url.strip()) == wanted:
        return os.path.relpath(repo_root, os.getcwd())

    modules_file = os.path.join(repo_root, ".gitmodules")
    if os.path.exists(modules_file):
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            parser.read(modules_file, encoding="utf-8")
        except Exception:
            parser = None
        if parser:
            for section in parser.sections():
                url_value = parser.get(section, "url", fallback="")
                path_value = parser.get(section, "path", fallback="")
                if not path_value or normalize_git_url(url_value) != wanted:
                    continue
                candidate = os.path.join(repo_root, path_value)
                if os.path.isdir(candidate):
                    return os.path.relpath(candidate, os.getcwd())
    return None


def print_summary(args, data):
    print(f"MR !{args.mr}: {data.get('title', '')}")
    print(f"{data.get('source_branch', '?')} -> {data.get('target_branch', '?')}")
    local = find_local_repo(args.host, args.project)
    if local:
        print(f"Локально: {local}")
    for change in data.get("changes", []):
        print(change.get("new_path", ""))


def cmd_summary(args):
    data = load_mr(args.host, args.project, args.mr, args.refresh)
    print_summary(args, data)


def cmd_diff(args):
    data = load_mr(args.host, args.project, args.mr, args.refresh)
    for change in select_changes(data, args.paths):
        print_annotated_diff(change.get("new_path", ""), change.get("diff", ""))


def cmd_review(args):
    data = load_mr(args.host, args.project, args.mr, args.refresh)
    print_summary(args, data)
    for change in select_changes(data, args.paths):
        print_annotated_diff(change.get("new_path", ""), change.get("diff", ""))


def cmd_local(args):
    path = find_local_repo(args.host, args.project, args.root)
    if not path:
        die(f"Локальный клон {args.host}/{args.project} не найден (проверь .gitmodules или укажи --root)")
    print(path)


def output_file(host, project, mr, path, ref_name=""):
    folder = os.path.join(CACHE_DIR, f"mr{mr}_{project_key(host, project)}_files")
    if ref_name:
        folder = os.path.join(folder, re.sub(r"[^A-Za-z0-9._-]+", "_", ref_name))
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, path.replace("/", "__"))


def download_file(host, project, ref, path, out_path, force=False):
    if os.path.exists(out_path) and not force:
        return out_path, None
    enc_project = urllib.parse.quote(project, safe="")
    enc_file = urllib.parse.quote(path, safe="")
    enc_ref = urllib.parse.quote(ref, safe="")
    code, out, err = run([
        "glab", "api", "--hostname", host,
        f"projects/{enc_project}/repository/files/{enc_file}?ref={enc_ref}",
    ])
    if code != 0:
        return None, (err or out).strip()
    try:
        payload = json.loads(out)
        content = base64.b64decode(payload["content"]).decode("utf-8")
    except Exception as exc:
        return None, f"не удалось разобрать ответ: {exc}"
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(content)
    return out_path, None


def fetch_one(host, project, mr, data, path, force=False):
    out_path = output_file(host, project, mr, path)
    out_path, error = download_file(host, project, data.get("source_branch", "master"), path, out_path, force)
    return path, out_path, error


def fetch_many(args, paths):
    data = load_mr(args.host, args.project, args.mr, args.refresh)
    if not paths:
        paths = [c.get("new_path") for c in changed_files(data)]
    workers = min(8, max(1, len(paths)))
    results = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [
            pool.submit(fetch_one, args.host, args.project, args.mr, data, p, args.force)
            for p in paths
        ]
        for future in futures:
            results.append(future.result())
    for path, out_path, error in results:
        if error:
            print(f"FAIL {path}: {error}", file=sys.stderr)
        else:
            print(f"{path} -> {out_path}")
    return results


def fetch_any(args, path, ref):
    out_path = output_file(args.host, args.project, args.mr, path, ref)
    out_path, error = download_file(args.host, args.project, ref, path, out_path, args.force)
    return path, out_path, error


def cmd_file(args):
    data = load_mr(args.host, args.project, args.mr, args.refresh)
    if args.ref == "target":
        ref = data.get("target_branch", "master")
    elif args.ref == "source":
        ref = data.get("source_branch", "master")
    else:
        ref = args.ref
    workers = min(8, max(1, len(args.paths)))
    results = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(fetch_any, args, p, ref) for p in args.paths]
        for future in futures:
            results.append(future.result())
    for path, out_path, error in results:
        if error:
            print(f"FAIL {path}: {error}", file=sys.stderr)
        else:
            print(f"{path} -> {out_path}")
    if any(error for _, _, error in results):
        sys.exit(1)
    if args.lines:
        start, end = parse_lines(args.lines)
        for path, out_path, _ in results:
            if out_path:
                print_lines(path, out_path, start, end)


def parse_lines(spec):
    try:
        start_s, end_s = spec.split(":", 1)
        start = int(start_s) if start_s else 1
        end = int(end_s) if end_s else None
    except ValueError:
        die("--lines ожидает A:B, например 100:200")
    if start < 1 or (end is not None and end < start):
        die("--lines: неверный диапазон")
    return start, end


def print_lines(path, out_path, start, end):
    with open(out_path, encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    finish = len(lines) if end is None else min(end, len(lines))
    print(f"--- {path}:{start}-{finish} ---")
    for num in range(start, finish + 1):
        print(f"{num:4d} | {lines[num - 1]}")


def cmd_get(args):
    results = fetch_many(args, args.paths)
    if any(error for _, _, error in results):
        sys.exit(1)
    if args.lines:
        start, end = parse_lines(args.lines)
        for path, out_path, _ in results:
            if out_path:
                print_lines(path, out_path, start, end)


def lint_one(path, out_path):
    if path.endswith(".php"):
        cmd = ["php", "-l", out_path]
    elif path.endswith(".js"):
        cmd = ["node", "--check", out_path]
    else:
        return path, True, "пропуск (не PHP/JS)"
    code, out, err = run(cmd)
    return path, code == 0, (out + err).strip()


def cmd_lint(args):
    if not args.paths:
        die("Укажи файлы для проверки: lint <host> <project> <mr> <path...>")
    results = fetch_many(args, args.paths)
    files = [(path, out_path) for path, out_path, error in results if out_path]
    with ThreadPoolExecutor(max_workers=min(8, max(1, len(files)))) as pool:
        checks = list(pool.map(lambda item: lint_one(*item), files))
    failed = False
    for path, ok, message in checks:
        print(f"{'OK' if ok else 'FAIL'} {path}: {message}")
        if not ok:
            failed = True
    if failed or len(files) != len(args.paths):
        sys.exit(1)


def add_mr_args(parser):
    parser.add_argument("host")
    parser.add_argument("project", help="например, core2/renault/ordering")
    parser.add_argument("mr", type=int)
    parser.add_argument("--refresh", action="store_true", help="перезапросить MR, не использовать кэш")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_review = sub.add_parser("review")
    add_mr_args(p_review)
    p_review.add_argument("paths", nargs="*")
    p_review.set_defaults(func=cmd_review)

    p_summary = sub.add_parser("summary")
    add_mr_args(p_summary)
    p_summary.set_defaults(func=cmd_summary)

    p_diff = sub.add_parser("diff")
    add_mr_args(p_diff)
    p_diff.add_argument("paths", nargs="*")
    p_diff.set_defaults(func=cmd_diff)

    p_get = sub.add_parser("get")
    add_mr_args(p_get)
    p_get.add_argument("--force", action="store_true")
    p_get.add_argument("--lines", help="напечатать диапазон строк A:B (например, 100:200)")
    p_get.add_argument("paths", nargs="*", help="если не указаны — скачать все файлы MR")
    p_get.set_defaults(func=cmd_get)

    p_file = sub.add_parser("file")
    add_mr_args(p_file)
    p_file.add_argument("--ref", default="target",
                        help="target (целевая ветка MR), source (ветка MR) или имя ветки; по умолчанию target")
    p_file.add_argument("--force", action="store_true")
    p_file.add_argument("--lines", help="напечатать диапазон строк A:B (например, 100:200)")
    p_file.add_argument("paths", nargs="+", help="пути файлов в репозитории")
    p_file.set_defaults(func=cmd_file)

    p_local = sub.add_parser("local")
    p_local.add_argument("host")
    p_local.add_argument("project", help="например, core2/renault/ordering")
    p_local.add_argument("--root", help="корень workspace с .gitmodules (по умолчанию — git root текущей папки)")
    p_local.set_defaults(func=cmd_local)

    p_lint = sub.add_parser("lint")
    add_mr_args(p_lint)
    p_lint.add_argument("--force", action="store_true")
    p_lint.add_argument("paths", nargs="*")
    p_lint.set_defaults(func=cmd_lint)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
