#!/usr/bin/env python3
"""Помощник для проверки соответствия задачи GitLab и MR.

Команды:
  issue <host> <project> <iid>  — заголовок, описание и комментарии задачи
  mrs   <host> <project> <iid>  — MR из раздела «Разработка» задачи в master/main (включая принятые)
  check <host> <project> <iid>  — issue и mrs одним вызовом
  image <host> <project> <path> — скачать картинку из описания/комментария
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

CACHE_DIR = "/tmp/kilo"
CACHE_TTL = 600  # секунд
TARGET_BRANCHES = {"master", "main"}
MAX_COMMENT_CHARS = 4000
MR_URL_RE = re.compile(r"https?://[^\s)\]]+/-/merge_requests/\d+")
MR_REF_RE = re.compile(r"(?<![A-Za-z0-9_./-])((?:[A-Za-z0-9_.-]+/)+[A-Za-z0-9_.-]+)!(\d+)")
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
IMAGE_URL_RE = re.compile(r"!\[[^\]]*\]\(([^)]+)\)")


def die(msg):
    print(msg, file=sys.stderr)
    sys.exit(1)


def run(cmd):
    proc = subprocess.run(cmd, capture_output=True, text=True)
    return proc.returncode, proc.stdout, proc.stderr


def glab_api(host, endpoint):
    code, out, err = run(["glab", "api", "--hostname", host, endpoint])
    if code != 0:
        raise RuntimeError((err or out).strip() or "glab api вернул ошибку")
    return out


def clean_text(text, max_chars=MAX_COMMENT_CHARS):
    text = HTML_COMMENT_RE.sub("", text or "").strip()
    if max_chars and len(text) > max_chars:
        text = text[:max_chars].rstrip() + "\n...(обрезано)"
    return text


def project_key(host, project):
    return hashlib.sha1(f"{host}/{project}".encode("utf-8")).hexdigest()[:10]


def cache_path(host, project, iid, kind):
    return os.path.join(CACHE_DIR, f"task{iid}_{project_key(host, project)}_{kind}.json")


def is_cache_fresh(path):
    try:
        return os.path.getsize(path) > 0 and (time.time() - os.path.getmtime(path)) <= CACHE_TTL
    except OSError:
        return False


def load_cached(host, project, iid, kind, refresh, fetcher):
    os.makedirs(CACHE_DIR, exist_ok=True)
    path = cache_path(host, project, iid, kind)
    if refresh or not is_cache_fresh(path):
        data = fetcher()
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
        return data
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception as exc:
        die(f"Не удалось разобрать {path}: {exc}")


def fetch_issue(host, project, iid):
    enc = urllib.parse.quote(project, safe="")
    return json.loads(glab_api(host, f"projects/{enc}/issues/{iid}"))


def fetch_notes(host, project, iid):
    enc = urllib.parse.quote(project, safe="")
    notes = []
    page = 1
    while True:
        endpoint = (
            f"projects/{enc}/issues/{iid}/notes"
            f"?per_page=100&page={page}&sort=asc&order_by=created_at"
        )
        batch = json.loads(glab_api(host, endpoint))
        if not isinstance(batch, list) or not batch:
            break
        notes.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return notes


def fetch_related_mrs(host, project, iid):
    enc = urllib.parse.quote(project, safe="")
    out = glab_api(host, f"projects/{enc}/issues/{iid}/related_merge_requests")
    data = json.loads(out)
    return data if isinstance(data, list) else []


def load_bundle(host, project, iid, refresh):
    """Загружает issue, notes и related MR; независимые запросы идут параллельно."""
    os.makedirs(CACHE_DIR, exist_ok=True)
    tasks = {
        "issue": lambda: fetch_issue(host, project, iid),
        "notes": lambda: fetch_notes(host, project, iid),
        "related": lambda: fetch_related_mrs(host, project, iid),
    }
    result = {}
    to_fetch = []
    for kind, fetcher in tasks.items():
        path = cache_path(host, project, iid, kind)
        if not refresh and is_cache_fresh(path):
            try:
                with open(path, encoding="utf-8") as fh:
                    result[kind] = json.load(fh)
                continue
            except Exception:
                pass
        to_fetch.append((kind, fetcher, path))

    if to_fetch:
        with ThreadPoolExecutor(max_workers=len(to_fetch)) as pool:
            futures = [(kind, path, pool.submit(fetcher)) for kind, fetcher, path in to_fetch]
            for kind, path, future in futures:
                try:
                    data = future.result()
                except Exception as exc:
                    if kind == "related":
                        print(f"Не удалось получить связанные MR: {exc}", file=sys.stderr)
                        result[kind] = []
                        continue
                    die(f"Не удалось получить {kind}: {exc}")
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(data, fh, ensure_ascii=False)
                result[kind] = data

    return result.get("issue") or {}, result.get("notes") or [], result.get("related") or []


def render_issue(iid, issue, notes):
    lines = []
    lines.append(f"Задача #{iid}: {issue.get('title', '')}")
    lines.append(f"Состояние: {issue.get('state', '')}")
    author = (issue.get("author") or {}).get("username", "")
    if author:
        lines.append(f"Автор: {author}")
    lines.append("")
    lines.append("=== ОПИСАНИЕ ===")
    lines.append(clean_text(issue.get("description")) or "(пусто)")
    lines.append("")
    lines.append("=== КОММЕНТАРИИ ===")
    visible = [n for n in notes if not n.get("system")]
    if not visible:
        lines.append("(нет)")
        return "\n".join(lines)
    for note in visible:
        note_author = (note.get("author") or {}).get("username", "")
        created = (note.get("created_at") or "")[:10]
        lines.append(f"--- {note_author} ({created}) ---")
        lines.append(clean_text(note.get("body")))
        lines.append("")
    return "\n".join(lines)


def find_mr_links(host, texts):
    found = {}
    for text in texts:
        for url in MR_URL_RE.findall(text or ""):
            parsed = urllib.parse.urlparse(url)
            if parsed.hostname and parsed.hostname.lower() != host.lower():
                continue
            match = re.search(r"/(.+?)/-/merge_requests/(\d+)", parsed.path)
            if match:
                found[(match.group(1), int(match.group(2)))] = (match.group(1), int(match.group(2)))
        for project, number in MR_REF_RE.findall(text or ""):
            if project and number:
                found[(project, int(number))] = (project, int(number))
    return list(found.values())


def mr_mention_order(host, texts):
    """Позиция последнего упоминания MR: чем больше, тем свежее (проверять первым)."""
    order = {}
    for idx, text in enumerate(texts):
        for proj, number in find_mr_links(host, [text]):
            order[(proj, int(number))] = idx
    return order


def fetch_mr(host, project, mr_iid):
    enc = urllib.parse.quote(project, safe="")
    return json.loads(glab_api(host, f"projects/{enc}/merge_requests/{mr_iid}"))


def project_from_mr(mr):
    web_url = mr.get("web_url") or ""
    parsed = urllib.parse.urlparse(web_url)
    match = re.search(r"^/(.+?)/-/merge_requests/\d+", parsed.path)
    if match:
        return match.group(1)
    refs = mr.get("references") or {}
    full = refs.get("full") or ""
    match = MR_REF_RE.match(full)
    if match:
        return match.group(1)
    return None


def render_mrs(host, project, issue, notes, related):
    candidates = []
    for mr in related:
        proj = project_from_mr(mr) or project
        candidates.append((proj, mr))

    texts = [issue.get("description") or ""] + [n.get("body") or "" for n in notes]
    if not candidates:
        for proj, number in find_mr_links(host, texts):
            if not any(p == proj and int(m.get("iid", 0)) == number for p, m in candidates):
                candidates.append((proj, number))

    mention_order = mr_mention_order(host, texts)
    seen = set()
    selected = []
    skipped = []
    failed = []
    for proj, item in candidates:
        if isinstance(item, dict):
            mr = item
            proj = project_from_mr(mr) or proj
            number = int(mr.get("iid", 0))
        else:
            number = int(item)
            mr = None
        key = (proj, number)
        if key in seen:
            continue
        seen.add(key)
        if mr is None or not mr.get("target_branch") or not mr.get("state"):
            try:
                mr = fetch_mr(host, proj, number)
            except Exception:
                failed.append((proj, number))
                continue
        target = mr.get("target_branch") or ""
        if target not in TARGET_BRANCHES:
            skipped.append((proj, number, mr, f"целевая ветка: {target}"))
            continue
        selected.append((proj, mr, mention_order.get(key, -1)))

    selected.sort(key=lambda item: (
        0 if (item[1].get("state") or "") == "opened" else 1,
        -item[2],
        item[0] != project,
    ))
    state_labels = {"opened": "открыт", "merged": "принят", "closed": "закрыт"}
    lines = []
    if not selected:
        lines.append("Подходящих MR в master/main по задаче не найдено.")
    elif len(selected) > 1:
        lines.append("MR взяты из задачи (раздел «Разработка»). Проверяй по порядку; "
                     "следующий — только если предыдущий не покрывает задачу.")
    for proj, mr, _ in selected:
        number = mr.get("iid")
        state = mr.get("state") or ""
        state_label = state_labels.get(state, state)
        lines.append(f"MR !{number} ({proj}) — {state_label}")
        lines.append(f"  Заголовок: {mr.get('title', '')}")
        lines.append(f"  Ветки: {mr.get('source_branch', '?')} -> {mr.get('target_branch', '?')}")
        lines.append(f"  Ссылка: {mr.get('web_url', '')}")
    if skipped:
        lines.append("")
        lines.append("Пропущены (их проверять не надо):")
        for proj, number, mr, reason in skipped:
            title = mr.get("title", "")
            suffix = f" — {title}" if title else ""
            lines.append(f"  !{number} ({proj}): {reason}{suffix}")
    if failed:
        lines.append("")
        lines.append("Не удалось получить:")
        for proj, number in failed:
            lines.append(f"  !{number} ({proj}): нет доступа или MR не найден")
    return "\n".join(lines)


def cmd_issue(args):
    issue, notes, _ = load_bundle(args.host, args.project, args.iid, args.refresh)
    print(render_issue(args.iid, issue, notes))


def cmd_mrs(args):
    issue, notes, related = load_bundle(args.host, args.project, args.iid, args.refresh)
    print(render_mrs(args.host, args.project, issue, notes, related))


def cmd_check(args):
    issue, notes, related = load_bundle(args.host, args.project, args.iid, args.refresh)
    print(render_issue(args.iid, issue, notes))
    print()
    print("=== СВЯЗАННЫЕ MR ===")
    print(render_mrs(args.host, args.project, issue, notes, related))


def download_image(host, project, url_or_path):
    url = url_or_path.strip()
    if url.startswith("/"):
        url = f"https://{host}/{project.strip('/')}{url}"
    elif not url.startswith("http"):
        die("Ожидается ссылка вида /uploads/... или полный URL")

    if "/uploads/" in url:
        url = urllib.parse.quote(url, safe=":/?#[]@!$&'()*+,;=%~")

    code, out, _ = run(["glab", "config", "get", "token", "--host", host])
    token = out.strip() if code == 0 else ""
    headers = {"User-Agent": "task-review/1.0"}
    if token:
        headers["PRIVATE-TOKEN"] = token

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            content_type = (resp.headers.get("Content-Type") or "").lower()
            data = resp.read()
            final_url = resp.geturl()
    except Exception as exc:
        die(f"Не удалось скачать картинку: {exc}")

    if "text/html" in content_type or data[:200].lstrip().startswith(b"<"):
        if "sign_in" in final_url or b"Sign in" in data[:4000]:
            die(
                "Не удалось скачать картинку: GitLab вернул страницу входа "
                "(нужна веб-сессия браузера). Открой скриншот вручную или скажи, "
                "что не удалось его открыть."
            )
        die("Не удалось скачать картинку: GitLab вернул HTML вместо изображения")

    ext = os.path.splitext(urllib.parse.urlparse(url).path)[1] or ".bin"
    name = hashlib.sha1(url.encode("utf-8")).hexdigest()[:10] + ext
    os.makedirs(CACHE_DIR, exist_ok=True)
    path = os.path.join(CACHE_DIR, f"task_image_{name}")
    with open(path, "wb") as fh:
        fh.write(data)
    print(path)


def cmd_image(args):
    download_image(args.host, args.project, args.url)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    for name, func in (("issue", cmd_issue), ("mrs", cmd_mrs), ("check", cmd_check)):
        p = sub.add_parser(name)
        p.add_argument("host")
        p.add_argument("project", help="например, core2/renault/ordering")
        p.add_argument("iid", type=int)
        p.add_argument("--refresh", action="store_true")
        p.set_defaults(func=func)

    p_image = sub.add_parser("image")
    p_image.add_argument("host")
    p_image.add_argument("project", help="например, core2/renault/ordering")
    p_image.add_argument("url", help="ссылка из markdown вида /uploads/... или полный URL")
    p_image.set_defaults(func=cmd_image)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
