"""Build a model brief from one network's latest statistics and hypotheses."""

import json
import re
import statistics
from pathlib import Path

import networks
from paths import STATE, VAULT, _parse, cfg, path


NETWORKS = networks.enabled()


def _state(network):
    filename = STATE / "threads.json" if network == "threads" else STATE / "social" / f"{network}.json"
    if not filename.is_file():
        raise SystemExit(
            f"no {network} statistics: run '" + ("autoposter threads fetch" if network == "threads" else f"autoposter social fetch {network}") + "'"
        )
    return filename, json.loads(filename.read_text(encoding="utf-8"))


def _views(post):
    return (post.get("stats") or {}).get("views")


def _published_languages(network):
    """Map published permalinks to the language recorded in their post notes."""
    posts_dir = path("posts", "posts")
    found = {}
    if not posts_dir.is_dir():
        return found
    for note in posts_dir.rglob("*.md"):
        match = re.match(r"---\n(.*?)\n---", note.read_text(encoding="utf-8"), re.S)
        front = _parse(match.group(1)) if match else {}
        permalink = str(front.get(f"published_{network}") or "").strip()
        language = str(front.get("language") or "").strip()
        if permalink and language:
            found[permalink] = language
    return found


def build(network):
    if networks.hidden(network):
        raise SystemExit(networks.not_in_release(network))
    if network not in NETWORKS:
        raise SystemExit(f"unknown network: {network}; choose from {', '.join(NETWORKS)}")
    filename, state = _state(network)
    posts = [post for post in state.get("posts", []) if _views(post) is not None]
    published_languages = _published_languages(network)
    posts.sort(key=lambda post: _views(post), reverse=True)
    hypothesis_dir = path("hypotheses", "hypotheses")
    hypotheses = sorted(hypothesis_dir.glob("*.md")) if hypothesis_dir.is_dir() else []
    output = STATE / "model" / f"{network}.md"
    output.parent.mkdir(parents=True, exist_ok=True)
    configured_language = cfg.get("content_language") or ""
    languages = configured_language if isinstance(configured_language, list) else [configured_language]
    languages = [str(item).strip() for item in languages if str(item).strip()]
    language = ", ".join(languages)
    language_rule = (f"Write each draft in one of these content languages: {language}." if languages else
                     "Infer the draft language from the account profile and previous posts, and keep it consistent.")
    lines = [f"# Next batch brief · {network}", "",
             f"Statistics source: `{filename.relative_to(VAULT)}` · fetched: {state.get('fetched', 'unknown')}.",
             f"Content language: {language or 'infer from profile and previous posts'}.",
             "", "## Strongest posts by views", ""]
    for post in posts[:10]:
        text = " ".join((post.get("text") or "").split())[:180]
        lines.append(f"- {_views(post)} views · {text}")
    if not posts:
        lines.append("- No posts with view statistics yet.")
    by_language = {}
    for post in posts:
        language_name = str(post.get("language") or published_languages.get(str(post.get("permalink") or "")) or "").strip()
        if language_name:
            by_language.setdefault(language_name, []).append(_views(post))
    if by_language:
        lines += ["", "## Results by content language", ""]
        for language_name, views in sorted(by_language.items()):
            lines.append(f"- {language_name}: {len(views)} posts · median views {statistics.median(views):g}")
    lines += ["", "## Open hypotheses", ""]
    lines += [f"- `{item.relative_to(VAULT)}`" for item in hypotheses] or ["- No hypothesis files yet."]
    lines += [
        "", "## Task for the model", "", language_rule,
        "Read `profile/`, `rules/`, the hypothesis files above, and the full statistics file. ",
        "Propose the next small batch in `posts/`. Every draft must name the hypothesis it tests, set its single ",
        "`language`, keep `approved: no`, and contain no invented facts. Do not publish or change approval.", "",
    ]
    output.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    return output


def main(argv=None):
    import sys
    args = list(sys.argv[1:] if argv is None else argv)
    network = args[0] if args else "threads"
    output = build(network)
    print(f"model brief: {output.relative_to(VAULT)}")
