"""Academic Paper Management & Interactive LaTeX Studio backend for agent-desk.

Features:
- Auto-discovers LaTeX / .docx manuscripts under DESK_PAPERS_DIR
  along with all version directories (newest first).
- Parses LaTeX into structured web sections, figures (auto-converting PDF figures to cached
  high-DPI PNGs via pdftoppm), IEEE/booktabs tables, KaTeX-ready math, BibTeX citations, and
  cross-references.
- Scans Four-Reviewer JSON score bundles (Review/*four-reviewers*/scores.json + R1..R4.json)
  as well as legacy HTML/PDF review reports.
- Supports safe section-level editing, figure layout editing (width/placement/caption),
  full-source saving with automatic timestamped backups, and async latexmk PDF compilation.
"""

import asyncio
import difflib
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import time
import zipfile
from datetime import datetime
from pathlib import Path

from aiohttp import web
from config import DATA_DIR, PAPERS_DIR, same_origin

PAPER_ROOT = PAPERS_DIR
DESK_ROOT = Path(__file__).resolve().parent
FIG_CACHE_DIR = DATA_DIR / ".paper_fig_cache"
BACKUP_DIR = DATA_DIR / ".paper_backups"
REVIEW_STATE_FILE = DATA_DIR / ".paper_review_state.json"
FIG_CACHE_DIR.mkdir(parents=True, exist_ok=True)
BACKUP_DIR.mkdir(parents=True, exist_ok=True)

_COMPILE_LOCKS = {}

VENUE_HINTS = {}


def _safe_under(base: Path, target: Path) -> bool:
    try:
        target.resolve().relative_to(base.resolve())
        return True
    except ValueError:
        return False


def _version_sort_key(ver_name: str, tex_path: Path):
    m = re.search(r"v(?:ersion)?[_-]?(\d+)", ver_name, re.I)
    num = int(m.group(1)) if m else 0
    try:
        mt = tex_path.stat().st_mtime
    except OSError:
        mt = 0.0
    return (num, mt, ver_name)


def _discover_versions(paper_dir: Path):
    """Find all versioned main.tex files inside a paper directory."""
    found = []
    # Pattern 1: <paper>/<ver>/Latex/main.tex
    for child in paper_dir.iterdir():
        if not child.is_dir():
            continue
        cand = child / "Latex" / "main.tex"
        if cand.is_file():
            found.append({
                "version": child.name,
                "ver_dir": child,
                "latex_dir": child / "Latex",
                "tex_path": cand,
            })
        # Pattern 2: <paper>/<rev>/Latex/versionX/main.tex
        latex_dir = child / "Latex"
        if latex_dir.is_dir():
            for sub in latex_dir.iterdir():
                if sub.is_dir() and (sub / "main.tex").is_file():
                    found.append({
                        "version": f"{child.name}/{sub.name}",
                        "ver_dir": child,
                        "latex_dir": sub,
                        "tex_path": sub / "main.tex",
                    })
    # Pattern 3: <paper>/Latex/main.tex directly
    direct = paper_dir / "Latex" / "main.tex"
    if direct.is_file():
        found.append({
            "version": "main",
            "ver_dir": paper_dir,
            "latex_dir": paper_dir / "Latex",
            "tex_path": direct,
            "kind": "latex",
        })
    # Pattern 4: .docx manuscripts when no LaTeX found
    if not found:
        for docx_f in paper_dir.glob("*.docx"):
            if docx_f.name.startswith("~$"):
                continue
            found.append({
                "version": docx_f.stem,
                "ver_dir": paper_dir,
                "latex_dir": paper_dir,
                "tex_path": docx_f,
                "kind": "docx",
            })
    for item in found:
        item.setdefault("kind", "latex")
    found.sort(key=lambda x: _version_sort_key(x["version"], x["tex_path"]), reverse=True)
    return found


def _discover_response_files(ver_dir: Path, latex_dir: Path):
    """Find Response to Reviewers PDFs/DOCX/HTML in the paper version directory."""
    found = []
    seen = set()
    for base in (ver_dir / "Response", ver_dir, latex_dir):
        if not base.is_dir():
            continue
        for f in sorted(base.iterdir(), reverse=True):
            if not f.is_file() or f.name.startswith("~$"):
                continue
            low = f.name.lower()
            if ("response" in low or "rebuttal" in low or "reply" in low) and f.suffix.lower() in (".pdf", ".html"):
                key = str(f.resolve())
                if key in seen:
                    continue
                seen.add(key)
                rel = str(f.resolve().relative_to(PAPER_ROOT))
                found.append({"name": f.name, "rel": rel, "ext": f.suffix.lower().lstrip(".")})
    return found[:8]


def _read_json_safe(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


DEFAULT_FOUR_ROLES = [
    "Contribution and significance",
    "Quantitative evidence",
    "Experimental design and reproducibility",
    "Figures and scientific interpretation",
]


def _discover_four_reviews(paper_dir: Path, ver_dir: Path, paper_id: str, version: str):
    """Discover Four-Reviewer bundles (scores.json and/or R1..R4.json) and other review PDFs."""
    rounds = []
    other_reviews = []
    search_roots = []  # list of (root_path, source_version_label)

    def _add_root(cand: Path, src_ver: str):
        if cand.is_dir():
            r = cand.resolve()
            if all(existing[0] != r for existing in search_roots):
                search_roots.append((r, src_ver))

    for sub in ("Review", "Reviews"):
        _add_root(ver_dir / sub, version)
    for sub in ("reviews", "Review"):
        _add_root(paper_dir / sub, "")
    # Also scan sibling version Review dirs so full multi-round score history & PDFs stay synced across versions
    for sib in sorted(paper_dir.iterdir(), reverse=True):
        if not sib.is_dir() or sib.name.startswith("."):
            continue
        for sub in ("Review", "Reviews"):
            _add_root(sib / sub, sib.name)

    seen_dirs = set()
    for root, src_ver in search_roots:
        for item in sorted(root.iterdir(), reverse=True):
            if item.is_dir():
                has_scores = (item / "scores.json").is_file()
                has_r_files = (item / "R1.json").is_file() and (item / "R2.json").is_file()
                if not (has_scores or has_r_files):
                    continue
                key = str(item.resolve())
                if key in seen_dirs:
                    continue
                seen_dirs.add(key)
                sc = _read_json_safe(item / "scores.json") if has_scores else {}
                sc = sc or {}
                reviewers = []
                roles = sc.get("roles") or []
                scores = list(sc.get("scores") or [])
                parsed_scores = []
                mtimes = []
                if has_scores:
                    try:
                        mtimes.append((item / "scores.json").stat().st_mtime)
                    except OSError:
                        pass
                for idx in range(1, 5):
                    rp = item / f"R{idx}.json"
                    if rp.is_file():
                        try:
                            mtimes.append(rp.stat().st_mtime)
                        except OSError:
                            pass
                    rdata = _read_json_safe(rp) if rp.is_file() else {}
                    rdata = rdata or {}
                    role_name = (
                        (roles[idx - 1] if idx - 1 < len(roles) else None)
                        or rdata.get("Role")
                        or rdata.get("role")
                        or DEFAULT_FOUR_ROLES[idx - 1]
                    )
                    r_score = rdata.get("Score")
                    if r_score is None:
                        r_score = rdata.get("score")
                    if r_score is None and idx - 1 < len(scores):
                        r_score = scores[idx - 1]
                    if r_score is not None:
                        try:
                            parsed_scores.append(float(r_score))
                        except (TypeError, ValueError):
                            pass
                    reviewers.append({
                        "id": f"R{idx}",
                        "role": role_name,
                        "score": r_score,
                        "weaknesses": rdata.get("Weakness") or rdata.get("Weaknesses") or [],
                        "questions": rdata.get("Questions") or [],
                        "strengths": rdata.get("Strength") or rdata.get("Strengths") or [],
                        "raw": rdata,
                    })
                if not scores and parsed_scores:
                    scores = [int(x) if x.is_integer() else x for x in parsed_scores]
                mean_val = sc.get("arithmetic_mean")
                if mean_val is None and parsed_scores:
                    mean_val = round(sum(parsed_scores) / len(parsed_scores), 2)
                # Find any review PDF inside this round folder
                pdf_rel = None
                for pdf in sorted(item.glob("*.pdf")):
                    if pdf.name.lower() != "paper.pdf":
                        pdf_rel = str(pdf.resolve().relative_to(PAPER_ROOT))
                        break
                mtime = max(mtimes) if mtimes else 0.0
                base_label = item.name.replace("-four-reviewers", "")
                label = f"{src_ver} · {base_label}" if (src_ver and src_ver != version) else base_label
                rounds.append({
                    "id": f"{src_ver}/{item.name}" if src_ver else item.name,
                    "label": label,
                    "version": src_ver or version,
                    "venue": sc.get("venue") or VENUE_HINTS.get(paper_id, ""),
                    "effort": sc.get("effort") or "",
                    "arithmetic_mean": mean_val,
                    "scores": scores,
                    "roles": [r["role"] for r in reviewers],
                    "adaptation": sc.get("adaptation") or "",
                    "reviewers": reviewers,
                    "pdf_rel": pdf_rel,
                    "mtime": mtime,
                })
            elif item.is_file() and item.suffix.lower() in (".pdf", ".html"):
                rel = str(item.resolve().relative_to(PAPER_ROOT))
                if all(x["rel"] != rel for x in other_reviews):
                    other_reviews.append({
                        "name": item.name,
                        "ext": item.suffix.lower().lstrip("."),
                        "rel": rel,
                        "mtime": item.stat().st_mtime,
                    })
    rounds.sort(key=lambda r: (r["mtime"], r["id"]), reverse=True)
    other_reviews.sort(key=lambda x: (x["mtime"], x["name"]), reverse=True)
    return rounds, other_reviews[:12]


def list_papers():
    """Return all discovered LaTeX papers with versions and latest four-review summary."""
    papers = []
    if not PAPER_ROOT.is_dir():
        return papers
    dirs = [d for d in PAPER_ROOT.iterdir() if d.is_dir() and not d.name.startswith(".")]
    dirs.sort(key=lambda d: d.name.lower())

    for pdir in dirs:
        versions = _discover_versions(pdir)
        if not versions:
            continue
        latest = versions[0]
        title = latest["version"] if latest.get("kind") == "docx" else _extract_title_quick(latest["tex_path"])
        rounds, other_reviews = _discover_four_reviews(pdir, latest["ver_dir"], pdir.name, latest["version"])
        latest_review = rounds[0] if rounds else None
        papers.append({
            "id": pdir.name,
            "name": pdir.name,
            "title": title or pdir.name,
            "venue": (latest_review.get("venue") if latest_review else "") or VENUE_HINTS.get(pdir.name, ""),
            "kind": latest.get("kind", "latex"),
            "latest_version": latest["version"],
            "versions": [v["version"] for v in versions],
            "updated_at": latest["tex_path"].stat().st_mtime,
            "four_review_summary": {
                "mean": latest_review["arithmetic_mean"],
                "scores": latest_review["scores"],
                "round_count": len(rounds),
                "label": latest_review["label"],
            } if latest_review else None,
            "has_other_reviews": bool(other_reviews),
        })
    return papers


def _resolve_paper_version(paper_id: str, version: str = ""):
    pdir = (PAPER_ROOT / paper_id).resolve()
    if not _safe_under(PAPER_ROOT, pdir) or not pdir.is_dir():
        raise web.HTTPNotFound(text="Paper not found")
    versions = _discover_versions(pdir)
    if not versions:
        raise web.HTTPNotFound(text="No LaTeX manuscript found")
    if version:
        for v in versions:
            if v["version"] == version:
                return pdir, v, versions
        raise web.HTTPNotFound(text="Version not found")
    return pdir, versions[0], versions


# ---------------- LaTeX Parsing & Rich Web Rendering ----------------

def _extract_braced(text: str, start_idx: int):
    """Extract content inside balanced {...} starting at start_idx (pointing at '{').
    Returns (content, end_index_after_closing_brace)."""
    if start_idx >= len(text) or text[start_idx] != "{":
        return "", start_idx
    depth = 0
    i = start_idx
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start_idx + 1:i], i + 1
        i += 1
    return text[start_idx + 1:], len(text)


def _strip_comments(tex: str) -> str:
    out = []
    for ln in tex.splitlines():
        i = 0
        cut = len(ln)
        while i < len(ln):
            if ln[i] == "\\":
                i += 2
                continue
            if ln[i] == "%":
                cut = i
                break
            i += 1
        out.append(ln[:cut])
    return "\n".join(out)


def _clean_latex_inline_plain(s: str) -> str:
    """Convert small LaTeX strings (title, section heading, author) to clean plain text."""
    s = _strip_comments(s)
    # Remove \thanks{...}
    while True:
        m = re.search(r"\\thanks\s*\{", s)
        if not m:
            break
        _, end = _extract_braced(s, m.end() - 1)
        s = s[:m.start()] + s[end:]
    # \texorpdfstring{A}{B} -> B
    while True:
        m = re.search(r"\\texorpdfstring\s*\{", s)
        if not m:
            break
        _, end1 = _extract_braced(s, m.end() - 1)
        while end1 < len(s) and s[end1].isspace():
            end1 += 1
        if end1 < len(s) and s[end1] == "{":
            b, end2 = _extract_braced(s, end1)
            s = s[:m.start()] + b + s[end2:]
        else:
            s = s[:m.start()] + s[end1:]
    # Unwrap common wrappers: \mbox{}, \rev{}, \textbf{}, \emph{}, \textit{}, \MakeLowercase{}, \resizebox{..}{..}{...}, \makebox[..][..]{...}
    for _ in range(6):
        prev = s
        s = re.sub(r"\\(?:resizebox)\s*\{[^}]*\}\s*\{[^}]*\}\s*\{", "{", s)
        s = re.sub(r"\\(?:makebox)(?:\[[^\]]*\])*\s*\{", "{", s)
        s = re.sub(r"\\(?:mbox|rev|textbf|textit|emph|textrm|textsf|texttt|underline|MakeLowercase|MakeUppercase|textcolor\{[^}]*\})\s*\{", "{", s)
        # Flatten bare balanced braces around plain text
        s = re.sub(r"(?<!\\)\{([^{}]*)\}", r"\1", s)
        if s == prev:
            break
    s = s.replace("\\\\", " ").replace("~", " ").replace("\\&", "&").replace("\\%", "%").replace("\\_", "_")
    s = s.replace("---", "—").replace("--", "–")
    s = re.sub(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _extract_title_quick(tex_path: Path) -> str:
    try:
        raw = tex_path.read_text(encoding="utf-8", errors="replace")[:8000]
    except OSError:
        return ""
    m = re.search(r"\\title\s*(?:\[[^\]]*\])?\s*\{", raw)
    if not m:
        return ""
    content, _ = _extract_braced(raw, m.end() - 1)
    return _clean_latex_inline_plain(content)


def _parse_bibtex(latex_dir: Path):
    """Parse refs.bib (or any *.bib) into {key: {author, title, year, venue}}."""
    entries = {}
    bib_files = list(latex_dir.glob("*.bib"))
    for bf in bib_files:
        try:
            raw = bf.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for m in re.finditer(r"@(\w+)\s*\{\s*([^,\s]+)\s*,", raw):
            etype = m.group(1).lower()
            if etype in ("comment", "preamble", "string"):
                continue
            key = m.group(2).strip()
            body, _ = _extract_braced(raw, m.start() + m.group(0).find("{"))
            fields = {}
            for fm in re.finditer(r"(\w+)\s*=\s*(\{|\"|)(\s*)", body):
                fname = fm.group(1).lower()
                delim = fm.group(2)
                if delim == "{":
                    val, _ = _extract_braced(body, fm.start(2))
                elif delim == '"':
                    end_q = body.find('"', fm.end(2))
                    val = body[fm.end(2):end_q] if end_q != -1 else ""
                else:
                    rest = body[fm.end(2):].split(",", 1)[0]
                    val = rest.strip()
                if fname in ("title", "author", "year", "journal", "booktitle", "publisher", "doi", "url") and fname not in fields:
                    fields[fname] = _clean_latex_inline_plain(val)
            entries[key] = {
                "key": key,
                "author": fields.get("author", ""),
                "title": fields.get("title", key),
                "year": fields.get("year", ""),
                "venue": fields.get("journal") or fields.get("booktitle") or fields.get("publisher") or "",
            }
    return entries


def _roman(n: int) -> str:
    vals = [(1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"),
            (90, "XC"), (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")]
    out = []
    for v, sym in vals:
        while n >= v:
            out.append(sym)
            n -= v
    return "".join(out) or str(n)


def _resolve_figure_file(latex_dir: Path, fig_arg: str):
    """Resolve an \\includegraphics argument to an existing file path."""
    cleaned = fig_arg.strip().strip('"').strip("'")
    cand = (latex_dir / cleaned).resolve()
    if _safe_under(PAPER_ROOT, cand) and cand.is_file():
        return cand
    for ext in (".pdf", ".png", ".svg", ".jpg", ".jpeg", ".webp"):
        c2 = (latex_dir / (cleaned + ext)).resolve()
        if _safe_under(PAPER_ROOT, c2) and c2.is_file():
            return c2
    return None


def _parse_width_pct(opt_str: str) -> int:
    if not opt_str:
        return 100
    if "\\dimexpr" in opt_str:
        return 100
    m = re.search(r"width\s*=\s*([0-9]*\.?[0-9]+)\s*\\(?:textwidth|linewidth|columnwidth)", opt_str)
    if m:
        pct = int(round(float(m.group(1)) * 100))
        return max(30, min(100, pct))
    if re.search(r"width\s*=\s*\\(?:textwidth|linewidth|columnwidth)", opt_str):
        return 100
    return 95


def _parse_latex_to_web(raw_tex: str, paper_id: str, version: str, latex_dir: Path):
    """Parse main.tex into metadata, sections (with line spans), rendered HTML, figures, and citations."""
    lines = raw_tex.splitlines()
    bib_map = _parse_bibtex(latex_dir)

    # Extract title, authors, thanks
    title_match = re.search(r"\\title\s*(?:\[[^\]]*\])?\s*\{", raw_tex)
    title = _clean_latex_inline_plain(_extract_braced(raw_tex, title_match.end() - 1)[0]) if title_match else paper_id

    authors_plain = ""
    thanks_list = []
    author_match = re.search(r"\\author\s*(?:\[[^\]]*\])?\s*\{", raw_tex)
    if author_match:
        author_raw, _ = _extract_braced(raw_tex, author_match.end() - 1)
        # Extract \thanks{...}
        idx = 0
        while True:
            tm = re.search(r"\\thanks\s*\{", author_raw[idx:])
            if not tm:
                break
            t_start = idx + tm.end() - 1
            t_body, t_end = _extract_braced(author_raw, t_start)
            thanks_list.append(_clean_latex_inline_plain(t_body))
            idx = t_end
        authors_plain = _clean_latex_inline_plain(author_raw)

    # Locate \begin{document} ... \end{document}
    doc_start_m = re.search(r"\\begin\{document\}", raw_tex)
    doc_end_m = re.search(r"\\end\{document\}", raw_tex)
    body_start = doc_start_m.end() if doc_start_m else 0
    body_end = doc_end_m.start() if doc_end_m else len(raw_tex)
    doc_body = raw_tex[body_start:body_end]

    # Pre-scan labels & figure/table/section numbering for \ref{} resolution
    label_map = {}
    cite_order = []
    cite_index = {}

    def register_cite(key: str) -> int:
        k = key.strip()
        if k not in cite_index:
            cite_order.append(k)
            cite_index[k] = len(cite_order)
        return cite_index[k]

    # Pre-scan figures, tables, sections, equations for label resolution
    fig_counter = 0
    for fm in re.finditer(r"\\begin\{figure\*?\}(.*?)\\end\{figure\*?\}", doc_body, re.S):
        fig_counter += 1
        for lm in re.finditer(r"\\label\{([^}]+)\}", fm.group(1)):
            label_map[lm.group(1).strip()] = (f"Fig. {fig_counter}", f"fig-{fig_counter}")

    tab_counter = 0
    for tm in re.finditer(r"\\begin\{table\*?\}(.*?)\\end\{table\*?\}", doc_body, re.S):
        tab_counter += 1
        for lm in re.finditer(r"\\label\{([^}]+)\}", tm.group(1)):
            label_map[lm.group(1).strip()] = (f"Table {_roman(tab_counter)}", f"tab-{tab_counter}")

    eq_counter = 0
    for em in re.finditer(r"\\begin\{(equation|align|eqnarray)\}(.*?)\\end\{\1\}", doc_body, re.S):
        eq_counter += 1
        for lm in re.finditer(r"\\label\{([^}]+)\}", em.group(2)):
            label_map[lm.group(1).strip()] = (f"({eq_counter})", f"eq-{eq_counter}")

    # Find abstract & keywords
    abs_m = re.search(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", doc_body, re.S)
    abstract_raw = abs_m.group(1).strip() if abs_m else ""
    abstract_lines = None
    if abs_m:
        abs_start_off = body_start + abs_m.start()
        abs_end_off = body_start + abs_m.end()
        abstract_lines = (
            raw_tex[:abs_start_off].count("\n") + 1,
            raw_tex[:abs_end_off].count("\n") + 1,
        )

    kw_m = re.search(r"\\begin\{(?:IEEEkeywords|keyword)\}(.*?)\\end\{(?:IEEEkeywords|keyword)\}", doc_body, re.S)
    keywords = _clean_latex_inline_plain(kw_m.group(1)) if kw_m else ""

    # Find all top-level \section / \section* positions inside doc_body
    sec_matches = list(re.finditer(r"^[ \t]*\\section(\*?)\s*(?:\[[^\]]*\])?\s*\{", doc_body, re.M))

    # Build label map for sections & subsections
    s_num = 0
    for idx_s, sm in enumerate(sec_matches):
        starred = bool(sm.group(1))
        heading_raw, heading_end = _extract_braced(doc_body, sm.end() - 1)
        sec_end = sec_matches[idx_s + 1].start() if idx_s + 1 < len(sec_matches) else len(doc_body)
        chunk = doc_body[heading_end:sec_end]
        if not starred:
            s_num += 1
            sec_id = f"sec-{idx_s + 1}"
            sec_label_txt = f"Section {_roman(s_num)}"
        else:
            sec_id = f"sec-{idx_s + 1}"
            sec_label_txt = _clean_latex_inline_plain(heading_raw)
        # First label near heading
        lm = re.match(r"\s*\\label\{([^}]+)\}", chunk)
        if lm:
            label_map[lm.group(1).strip()] = (sec_label_txt, sec_id)
        sub_num = 0
        for sub_m in re.finditer(r"\\subsection(\*?)\s*(?:\[[^\]]*\])?\s*\{", chunk):
            sub_starred = bool(sub_m.group(1))
            _, sub_end = _extract_braced(chunk, sub_m.end() - 1)
            sub_num += 1
            sub_id = f"{sec_id}-sub-{sub_num}"
            sub_lm = re.match(r"\s*\\label\{([^}]+)\}", chunk[sub_end:])
            if sub_lm:
                letter = chr(ord("A") + (sub_num - 1) % 26)
                lbl_txt = f"{_roman(s_num)}-{letter}" if (not starred and not sub_starred) else f"Section {sub_num}"
                label_map[sub_lm.group(1).strip()] = (lbl_txt, sub_id)

    figures_out = []
    tables_out = []
    fig_seq = [0]
    tab_seq = [0]
    eq_seq = [0]

    def render_inline(txt: str) -> str:
        """Render inline LaTeX text into safe HTML while preserving KaTeX math delimiters."""
        txt = _strip_comments(txt)
        # Protect math spans first so regexes don't mangle math
        math_tokens = []

        def _stash_math(m):
            math_tokens.append(m.group(0))
            return f"@@MATH{len(math_tokens) - 1}@@"

        # $$...$$, \[...\], \(...\), and $...$
        txt = re.sub(r"\$\$.*?\$\$", _stash_math, txt, flags=re.S)
        txt = re.sub(r"\\\[.*?\\\]", _stash_math, txt, flags=re.S)
        txt = re.sub(r"\\\(.*?\\\)", _stash_math, txt, flags=re.S)
        txt = re.sub(r"(?<!\\)\$(?!\$)(?:\\.|[^$\\])+\$", _stash_math, txt)

        # Protect \url{} and \href{}{}
        link_tokens = []

        def _stash_link(url, label):
            u = html.escape(url.strip(), quote=True)
            lbl = html.escape(label.strip())
            link_tokens.append(f'<a href="{u}" target="_blank" rel="noopener">{lbl}</a>')
            return f"@@LINK{len(link_tokens) - 1}@@"

        while True:
            hm = re.search(r"\\href\s*\{", txt)
            if not hm:
                break
            u, e1 = _extract_braced(txt, hm.end() - 1)
            while e1 < len(txt) and txt[e1].isspace():
                e1 += 1
            if e1 < len(txt) and txt[e1] == "{":
                lbl, e2 = _extract_braced(txt, e1)
                txt = txt[:hm.start()] + _stash_link(u, _clean_latex_inline_plain(lbl)) + txt[e2:]
            else:
                break

        while True:
            um = re.search(r"\\url\s*\{", txt)
            if not um:
                break
            u, e1 = _extract_braced(txt, um.end() - 1)
            txt = txt[:um.start()] + _stash_link(u, u) + txt[e1:]

        # \IEEEPARstart{A}{bc}
        txt = re.sub(
            r"\\IEEEPARstart\s*\{([^{}]*)\}\s*\{([^{}]*)\}",
            lambda m: f"@@DROP{m.group(1)}@@{m.group(2)}",
            txt,
        )

        # \texorpdfstring{A}{B} -> B
        while True:
            tm = re.search(r"\\texorpdfstring\s*\{", txt)
            if not tm:
                break
            _, e1 = _extract_braced(txt, tm.end() - 1)
            while e1 < len(txt) and txt[e1].isspace():
                e1 += 1
            if e1 < len(txt) and txt[e1] == "{":
                b, e2 = _extract_braced(txt, e1)
                txt = txt[:tm.start()] + b + txt[e2:]
            else:
                break

        # Escape HTML
        s = html.escape(txt)

        # Inline citations \cite[opt]{a,b}
        def _rep_cite(m):
            opt = m.group(1) or ""
            keys = [k.strip() for k in m.group(2).split(",") if k.strip()]
            chips = []
            for k in keys:
                num = register_cite(k)
                entry = bib_map.get(k)
                tip = f"{entry['author']} ({entry['year']}). {entry['title']}" if entry else k
                chips.append(
                    f'<a class="cite-chip" href="#ref-{html.escape(k)}" title="{html.escape(tip, quote=True)}">{num}</a>'
                )
            extra = f", {opt.strip('[]')}" if opt else ""
            return f'<span class="cite-group">[{", ".join(chips)}{extra}]</span>'

        s = re.sub(r"\\cite(?:p|t|alp|num)?(\[[^\]]*\])?\{([^}]+)\}", _rep_cite, s)

        # Cross-references \ref{} / \eqref{}
        def _rep_ref(m):
            is_eq = m.group(1) == "eqref"
            k = m.group(2).strip()
            if k in label_map:
                lbl, anchor = label_map[k]
                display = lbl if is_eq else lbl
                return f'<a class="xref" href="#{anchor}">{html.escape(display)}</a>'
            return f'<span class="xref-missing">[{html.escape(k)}]</span>'

        s = re.sub(r"\\(eq)?ref\{([^}]+)\}", _rep_ref, s)

        # TIPA / IPA phonetic symbols
        ipa_map = {
            r"\textturnr": "ɹ", r"\textepsilon": "ɛ", r"\textopeno": "ɔ",
            r"\textscripta": "ɑ", r"\textrhookschwa": "ɚ", r"\textschwa": "ə",
            r"\textsci": "ɪ", r"\textupsilon": "ʊ", r"\textturnv": "ʌ",
            r"\textesh": "ʃ", r"\textyogh": "ʒ", r"\texttheta": "θ",
            r"\textthorn": "θ", r"\dh": "ð", r"\ng": "ŋ", r"\ae": "æ",
            r"\textlengthmark": "ː",
        }
        for k_ipa, v_ipa in ipa_map.items():
            s = re.sub(re.escape(k_ipa) + r"(?:\{\}|\b)", v_ipa, s)

        # Inline formatting macros (nested up to 4 levels)
        for _ in range(4):
            prev = s
            s = re.sub(r"\\textbf\{([^{}]*)\}", r"<strong>\1</strong>", s)
            s = re.sub(r"\\(?:textit|emph|cmd)\{([^{}]*)\}", r"<em>\1</em>", s)
            s = re.sub(r"\\texttt\{([^{}]*)\}", r"<code>\1</code>", s)
            s = re.sub(r"\\ph\{([^{}]*)\}", r'<span class="ipa-phone">/\1/</span>', s)
            s = re.sub(r"\\textipa\{([^{}]*)\}", r'<span class="ipa-phone">\1</span>', s)
            s = re.sub(r"\\rotatebox\{[^}]*\}\{([^{}]*)\}", r"\1", s)
            s = re.sub(r"\\rev\{([^{}]*)\}", r'<span class="tex-rev">\1</span>', s)
            s = re.sub(r"\\underline\{([^{}]*)\}", r"<u>\1</u>", s)
            s = re.sub(r"\\text(?:rm|sf|sc|normal)\{([^{}]*)\}", r"\1", s)
            s = re.sub(r"\\(?:mbox|hbox)\{([^{}]*)\}", r"\1", s)
            if s == prev:
                break

        # Special LaTeX escapes & typography
        s = re.sub(r"\\pp(?:\{\}|\b)", "&nbsp;pp", s)
        s = re.sub(r"\\quad(?:\{\}|\b)", "&emsp;", s)
        s = re.sub(r"\\qquad(?:\{\}|\b)", "&emsp;&emsp;", s)
        s = re.sub(r"\\label\{[^}]*\}", "", s)
        s = re.sub(r"\\(?:phantomsection|vspace|hspace|noindent|centering|raggedright|footnotesize|small|scriptsize|normalsize|large|Large|bf|it|em|sloppy|clearpage|newpage|pagebreak|xspace)\*?(?:\{[^}]*\})?", "", s)
        s = s.replace("~", "&nbsp;")
        s = s.replace("\\%", "%").replace("\\&amp;", "&amp;").replace("\\_", "_").replace("\\#", "#").replace("\\$", "$")
        s = s.replace("\\ ", " ").replace("\\,", "&thinsp;")
        s = s.replace("``", "“").replace("''", "”")
        s = s.replace("---", "—").replace("--", "–")
        s = re.sub(r"@@DROP(.*?)@@", r'<span class="dropcap">\1</span>', s)
        s = re.sub(r"\\\\(?:\[[^\]]*\])?", "<br>", s)

        # Restore links & math
        for idx_l, lhtml in enumerate(link_tokens):
            s = s.replace(f"@@LINK{idx_l}@@", lhtml)
        for idx_m, mraw in enumerate(math_tokens):
            s = s.replace(f"@@MATH{idx_m}@@", f'<span class="math-inline">{html.escape(mraw)}</span>')

        return s

    def render_table_env(env_body: str, is_starred: bool) -> str:
        tab_seq[0] += 1
        tnum = tab_seq[0]
        cap_m = re.search(r"\\caption\s*(?:\[[^\]]*\])?\s*\{", env_body)
        cap_html = ""
        cap_plain = ""
        if cap_m:
            cap_raw, _ = _extract_braced(env_body, cap_m.end() - 1)
            cap_html = render_inline(cap_raw)
            cap_plain = _clean_latex_inline_plain(cap_raw)

        # Extract tabular / tabularx
        tb_m = re.search(r"\\begin\{(tabularx?|array)\}(?:\{[^}]*\})?\{([^}]*)\}(.*?)\\end\{\1\}", env_body, re.S)
        table_html = ""
        if tb_m:
            tbody = _strip_comments(tb_m.group(3))
            # Split rows on \\ (not inside braces)
            raw_rows = re.split(r"\\\\(?:\s*\[[^\]]*\])?", tbody)
            rows_html = []
            in_header = True
            seen_midrule = False
            for r in raw_rows:
                r_clean = r.strip()
                if not r_clean:
                    continue
                if re.search(r"\\midrule|\\hline", r_clean):
                    if rows_html and in_header:
                        in_header = False
                        seen_midrule = True
                r_clean = re.sub(r"\\(?:toprule|midrule|bottomrule|hline|addlinespace|cmidrule(?:\([^)]*\))?\{[^}]*\})", "", r_clean).strip()
                if not r_clean:
                    continue
                # Split cells by unescaped &
                cells = re.split(r"(?<!\\)&", r_clean)
                tag = "th" if (in_header and not seen_midrule and len(rows_html) < 2) else "td"
                tds = []
                for cell in cells:
                    c = cell.strip()
                    colspan = 1
                    mc = re.match(r"\\multicolumn\{(\d+)\}\{[^}]*\}\{(.*)\}$", c, re.S)
                    if mc:
                        colspan = int(mc.group(1))
                        c = mc.group(2)
                    mr = re.match(r"\\multirow\{-?\d+\}\{[^}]*\}\{(.*)\}$", c, re.S)
                    if mr:
                        c = mr.group(1)
                    attr = f' colspan="{colspan}"' if colspan > 1 else ""
                    tds.append(f"<{tag}{attr}>{render_inline(c)}</{tag}>")
                rows_html.append(f"<tr>{''.join(tds)}</tr>")
                if re.search(r"\\midrule", r):
                    in_header = False
                    seen_midrule = True
            table_html = f'<div class="paper-table-scroll"><table class="paper-table"><tbody>{"".join(rows_html)}</tbody></table></div>'
        else:
            table_html = f'<pre class="tex-fallback">{html.escape(env_body.strip()[:1200])}</pre>'

        tables_out.append({"num": tnum, "roman": _roman(tnum), "caption": cap_plain})
        wide_cls = " wide-block" if is_starred else ""
        return (
            f'<div class="paper-table-card{wide_cls}" id="tab-{tnum}">'
            f'<div class="paper-table-cap"><strong>TABLE {_roman(tnum)}.</strong> {cap_html}</div>'
            f'{table_html}'
            f'</div>'
        )

    def render_figure_env(env_body: str, is_starred: bool, placement: str, raw_start: int, raw_end: int) -> str:
        fig_seq[0] += 1
        fnum = fig_seq[0]
        cap_m = re.search(r"\\caption\s*(?:\[[^\]]*\])?\s*\{", env_body)
        cap_html = ""
        cap_plain = ""
        cap_raw = ""
        if cap_m:
            cap_raw, _ = _extract_braced(env_body, cap_m.end() - 1)
            cap_html = render_inline(cap_raw)
            cap_plain = _clean_latex_inline_plain(cap_raw)

        imgs_html = []
        primary_width = 100
        primary_rel = ""
        for im in re.finditer(r"\\includegraphics\s*(?:\[([^\]]*)\])?\s*\{([^}]+)\}", env_body):
            opts = im.group(1) or ""
            arg = im.group(2).strip()
            w_pct = _parse_width_pct(opts)
            if not primary_rel:
                primary_width = w_pct
                primary_rel = arg
            resolved = _resolve_figure_file(latex_dir, arg)
            if resolved:
                rel_from_root = str(resolved.resolve().relative_to(PAPER_ROOT))
                img_url = f"/api/papers/{paper_id}/asset?version={version}&path={rel_from_root}"
                imgs_html.append(
                    f'<img class="paper-fig-img" src="{html.escape(img_url, quote=True)}" '
                    f'alt="Fig. {fnum}" style="width:{w_pct}%" loading="lazy" '
                    f'data-full-src="{html.escape(img_url, quote=True)}">'
                )
            else:
                imgs_html.append(f'<div class="paper-fig-missing">Figure file not found: {html.escape(arg)}</div>')

        if not imgs_html and "\\begin{tikzpicture}" in env_body:
            imgs_html.append(
                '<div class="paper-fig-tikz">'
                '<div class="tikz-badge">TikZ / PGFPlots 矢量图</div>'
                '<div class="tikz-hint">该图由 LaTeX TikZ 实时绘制，可一键切换到 PDF 预览查看完整矢量渲染。</div>'
                '<button type="button" class="tikz-pdf-btn">打开 PDF 预览</button>'
                '</div>'
            )

        figures_out.append({
            "index": fnum - 1,
            "num": fnum,
            "path": primary_rel,
            "width_pct": primary_width,
            "placement": placement or "!t",
            "starred": is_starred,
            "caption": cap_plain,
            "caption_tex": cap_raw,
            "start_line": raw_tex[:raw_start].count("\n") + 1,
            "end_line": raw_tex[:raw_end].count("\n") + 1,
        })
        wide_cls = " wide-block" if is_starred else ""
        return (
            f'<figure class="paper-figure{wide_cls}" id="fig-{fnum}" data-fig-idx="{fnum - 1}">'
            f'<div class="paper-fig-toolbar">'
            f'<span class="paper-fig-tag">Fig. {fnum} · {primary_width}%</span>'
            f'<button type="button" class="fig-edit-btn" data-fig-idx="{fnum - 1}" title="调整图片宽度、浮动位置与图注">排版 / 图注</button>'
            f'</div>'
            f'<div class="paper-fig-stage">{"".join(imgs_html)}</div>'
            f'<figcaption class="paper-fig-cap"><strong>Fig. {fnum}.</strong> {cap_html}</figcaption>'
            f'</figure>'
        )

    def render_section_body(chunk: str, base_offset: int, sec_id: str, sec_roman: str, starred: bool) -> tuple[str, list]:
        """Render a section's LaTeX body into HTML and extract subsections."""
        blocks = []
        subsections = []
        sub_count = 0

        # Tokenize top-level environments: figure, table, equation/align, itemize/enumerate, subsection/subsubsection
        pattern = re.compile(
            r"(\\begin\{figure(\*?)\}(?:\[([^\]]*)\])?.*?\\end\{figure\2\})"
            r"|(\\begin\{table(\*?)\}(?:\[([^\]]*)\])?.*?\\end\{table\5\})"
            r"|(\\begin\{(equation\*?|align\*?|eqnarray\*?|gather\*?)\}.*?\\end\{\8\})"
            r"|(\\begin\{(itemize|enumerate)\}.*?\\end\{\10\})"
            r"|(\\sub(?:sub)?section\*?\s*(?:\[[^\]]*\])?\s*\{)",
            re.S,
        )

        pos = 0
        while pos < len(chunk):
            m = pattern.search(chunk, pos)
            if not m:
                blocks.extend(_render_paragraphs(chunk[pos:], base_offset + pos))
                break
            if m.start() > pos:
                blocks.extend(_render_paragraphs(chunk[pos:m.start()], base_offset + pos))

            if m.group(1):  # figure
                is_star = bool(m.group(2))
                placement = m.group(3) or ""
                inner = re.sub(r"^\\begin\{figure\*?\}(?:\[[^\]]*\])?|\\end\{figure\*?\}$", "", m.group(1), flags=re.S)
                blocks.append(render_figure_env(inner, is_star, placement, base_offset + m.start(), base_offset + m.end()))
                pos = m.end()
            elif m.group(4):  # table
                is_star = bool(m.group(5))
                inner = re.sub(r"^\\begin\{table\*?\}(?:\[[^\]]*\])?|\\end\{table\*?\}$", "", m.group(4), flags=re.S)
                blocks.append(render_table_env(inner, is_star))
                pos = m.end()
            elif m.group(7):  # math env
                env_name = m.group(8)
                is_numbered = not env_name.endswith("*")
                eq_attr = ""
                eq_badge = ""
                if is_numbered:
                    eq_seq[0] += 1
                    eq_attr = f' id="eq-{eq_seq[0]}"'
                    eq_badge = f'<span class="eq-num">({eq_seq[0]})</span>'
                # Strip \label{...} inside math for clean KaTeX rendering
                cleaned_math = re.sub(r"\\label\{[^}]*\}", "", m.group(7))
                # Wrap in $$...$$ if equation/equation* so KaTeX auto-render handles it cleanly
                inner_math = re.sub(rf"^\\begin\{{{re.escape(env_name)}\}}|\\end\{{{re.escape(env_name)}\}}$", "", cleaned_math, flags=re.S).strip()
                if env_name.startswith("align"):
                    katex_tex = f"$$\\begin{{aligned}}\n{inner_math}\n\\end{{aligned}}$$"
                else:
                    katex_tex = f"$${inner_math}$$"
                blocks.append(f'<div class="paper-eq"{eq_attr}><div class="paper-eq-body">{html.escape(katex_tex)}</div>{eq_badge}</div>')
                pos = m.end()
            elif m.group(9):  # itemize / enumerate
                list_type = m.group(10)
                tag = "ol" if list_type == "enumerate" else "ul"
                inner = re.sub(rf"^\\begin\{{{list_type}\}}(?:\[[^\]]*\])?|\\end\{{{list_type}\}}$", "", m.group(9), flags=re.S)
                items = re.split(r"\\item(?:\[[^\]]*\])?\s*", inner)
                lis = [f"<li>{render_inline(it.strip())}</li>" for it in items if it.strip()]
                blocks.append(f'<{tag} class="paper-list">{"".join(lis)}</{tag}>')
                pos = m.end()
            elif m.group(11):  # subsection / subsubsection
                is_subsub = "subsubsection" in m.group(11)
                is_sub_star = "*" in m.group(11)
                head_raw, end_brace = _extract_braced(chunk, m.end() - 1)
                head_plain = _clean_latex_inline_plain(head_raw)
                head_html = render_inline(head_raw)
                if not is_subsub:
                    sub_count += 1
                    sub_id = f"{sec_id}-sub-{sub_count}"
                    letter = chr(ord("A") + (sub_count - 1) % 26)
                    prefix = f"{letter}. " if (not starred and not is_sub_star) else ""
                    subsections.append({"id": sub_id, "title": f"{prefix}{head_plain}"})
                    blocks.append(f'<h3 class="paper-h3" id="{sub_id}">{html.escape(prefix)}{head_html}</h3>')
                else:
                    blocks.append(f'<h4 class="paper-h4">{head_html}</h4>')
                pos = end_brace
            else:
                pos = m.end()

        return "\n".join(blocks), subsections

    def _render_paragraphs(text_chunk: str, chunk_offset: int = -1):
        out = []
        for pm in re.finditer(r"(?:[^\n]|\n(?!\s*\n))+", text_chunk):
            raw_p = pm.group(0)
            t = _strip_comments(raw_p)
            t = re.sub(r"\\(?:bibliographystyle|bibliography|appendices|appendix)\*?(?:\{[^}]*\})?", "", t)
            t = re.sub(r"\\label\{[^}]*\}", "", t)
            p = t.strip()
            if not p:
                continue
            rendered = render_inline(p)
            if not rendered.strip():
                continue
            if chunk_offset >= 0:
                abs_start = chunk_offset + pm.start()
                abs_end = chunk_offset + pm.end()
                sl = raw_tex[:abs_start].count("\n") + 1
                el = raw_tex[:abs_end].count("\n") + 1
                out.append(f'<p class="editable-para" data-start-line="{sl}" data-end-line="{el}" title="双击快速编辑此段落">{rendered}</p>')
            else:
                out.append(f"<p>{rendered}</p>")
        return out

    # Build sections list
    sections_out = []

    if abstract_raw:
        abs_inner_off = body_start + abs_m.start(1)
        abs_html = "\n".join(_render_paragraphs(abstract_raw, abs_inner_off))
        sections_out.append({
            "index": -1,
            "id": "sec-abstract",
            "number": "",
            "title": "Abstract",
            "short_title": "摘要",
            "html": abs_html,
            "subsections": [],
            "start_line": abstract_lines[0],
            "end_line": abstract_lines[1],
            "tex": "\n".join(lines[abstract_lines[0] - 1:abstract_lines[1]]),
        })

    sec_num = 0
    for idx_s, sm in enumerate(sec_matches):
        starred = bool(sm.group(1))
        heading_raw, heading_end = _extract_braced(doc_body, sm.end() - 1)
        sec_end = sec_matches[idx_s + 1].start() if idx_s + 1 < len(sec_matches) else len(doc_body)
        # Exclude trailing \bibliographystyle / \bibliography from last section
        raw_chunk = doc_body[heading_end:sec_end]
        bib_cut = re.search(r"^[ \t]*\\(?:bibliographystyle|bibliography)\{", raw_chunk, re.M)
        if bib_cut:
            raw_chunk = raw_chunk[:bib_cut.start()]
            actual_sec_end = heading_end + bib_cut.start()
        else:
            actual_sec_end = sec_end

        if not starred:
            sec_num += 1
            num_str = f"{_roman(sec_num)}."
        else:
            num_str = ""

        sec_id = f"sec-{idx_s + 1}"
        heading_plain = _clean_latex_inline_plain(heading_raw)
        start_line = raw_tex[:body_start + sm.start()].count("\n") + 1
        end_line = raw_tex[:body_start + actual_sec_end].count("\n") + 1
        sec_tex = "\n".join(lines[start_line - 1:end_line])

        sec_html, subsections = render_section_body(raw_chunk, body_start + heading_end, sec_id, _roman(sec_num), starred)

        sections_out.append({
            "index": idx_s,
            "id": sec_id,
            "number": num_str,
            "title": heading_plain,
            "short_title": f"{num_str} {heading_plain}".strip(),
            "html": sec_html,
            "subsections": subsections,
            "start_line": start_line,
            "end_line": end_line,
            "tex": sec_tex,
        })

    # Build ordered references list for all cited keys
    references = []
    for k in cite_order:
        entry = bib_map.get(k) or {"key": k, "author": "", "title": k, "year": "", "venue": ""}
        references.append({
            "num": cite_index[k],
            **entry,
        })

    # Compute word & page statistics
    def _count_words(html_str: str) -> int:
        plain = re.sub(r"<[^>]+>", " ", html_str)
        plain = html.unescape(plain)
        en = re.findall(r"[A-Za-z0-9]+(?:[-'][A-Za-z0-9]+)*", plain)
        zh = re.findall(r"[\u4e00-\u9fff]", plain)
        return len(en) + len(zh)

    abs_words = _count_words(sections_out[0]["html"]) if (sections_out and sections_out[0]["id"] == "sec-abstract") else 0
    total_words = sum(_count_words(s["html"]) for s in sections_out)
    est_pages = max(1, round((total_words / 780.0) + len(figures_out) * 0.45 + len(tables_out) * 0.35, 1))

    return {
        "title": title,
        "authors": authors_plain,
        "thanks": thanks_list,
        "keywords": keywords,
        "sections": sections_out,
        "figures": figures_out,
        "tables": tables_out,
        "references": references,
        "stats": {
            "abstract_words": abs_words,
            "total_words": total_words,
            "figures": len(figures_out),
            "tables": len(tables_out),
            "references": len(references),
            "est_pages": est_pages,
        },
        "raw_tex": raw_tex,
        "line_count": len(lines),
    }


def _convert_pdf_figure_to_png(pdf_path: Path) -> Path:
    """Convert page 1 of a PDF figure to a cached 200 DPI PNG using pdftoppm."""
    st = pdf_path.stat()
    key = hashlib.sha256(f"{pdf_path.resolve()}:{st.st_mtime_ns}:{st.st_size}".encode()).hexdigest()[:24]
    out_png = FIG_CACHE_DIR / f"{key}.png"
    if out_png.is_file() and out_png.stat().st_size > 0:
        return out_png
    tmp_prefix = FIG_CACHE_DIR / f"{key}.tmp"
    subprocess.run(
        ["pdftoppm", "-png", "-r", "200", "-f", "1", "-l", "1", "-singlefile", str(pdf_path), str(tmp_prefix)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=30,
    )
    generated = Path(str(tmp_prefix) + ".png")
    if not generated.is_file():
        raise RuntimeError("pdftoppm failed to produce PNG")
    os.replace(generated, out_png)
    return out_png


def _backup_tex(paper_id: str, tex_path: Path):
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    bdir = BACKUP_DIR / paper_id
    bdir.mkdir(parents=True, exist_ok=True)
    dst = bdir / f"main_{ts}.tex"
    shutil.copy2(tex_path, dst)
    # Keep last 30 backups per paper
    old = sorted(bdir.glob("main_*.tex"))[:-30]
    for f in old:
        f.unlink(missing_ok=True)
    return str(dst)


def _parse_docx_to_web(docx_path: Path, paper_id: str, version: str):
    """Parse a .docx manuscript into structured web sections, tables, and figures."""
    import docx

    doc = docx.Document(str(docx_path))
    st = docx_path.stat()
    cache_key = hashlib.sha256(f"{docx_path.resolve()}:{st.st_mtime_ns}:{st.st_size}".encode()).hexdigest()[:16]
    img_dir = FIG_CACHE_DIR / f"docx_{cache_key}"
    if not img_dir.is_dir():
        img_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(docx_path, "r") as zf:
            for member in zf.namelist():
                if member.startswith("word/media/") and not member.endswith("/"):
                    fname = Path(member).name
                    (img_dir / fname).write_bytes(zf.read(member))

    # Map rId -> media filename
    rid_to_media = {}
    for rel in doc.part.rels.values():
        if "image" in (rel.reltype or ""):
            rid_to_media[rel.rId] = Path(rel.target_ref).name

    # Iterate document body elements in exact document order (paragraphs & tables)
    from docx.oxml.text.paragraph import CT_P
    from docx.oxml.table import CT_Tbl
    from docx.text.paragraph import Paragraph
    from docx.table import Table

    sections = []
    cur_sec = {"id": "sec-front", "title": "封面与目录", "short_title": "封面与摘要", "blocks": [], "subsections": []}
    sec_idx = 0
    sub_idx = 0
    fig_num = 0
    tab_num = 0
    figures_out = []
    tables_out = []
    total_chars = 0

    def flush_sec():
        if cur_sec["blocks"]:
            sections.append({
                "index": len(sections),
                "id": cur_sec["id"],
                "number": "",
                "title": cur_sec["title"],
                "short_title": cur_sec["short_title"][:22],
                "html": "\n".join(cur_sec["blocks"]),
                "subsections": cur_sec["subsections"],
                "start_line": 0,
                "end_line": 0,
                "tex": "",
            })

    for child in doc.element.body.iterchildren():
        if isinstance(child, CT_P):
            p = Paragraph(child, doc)
            text = (p.text or "").strip()
            style_name = (p.style.name if p.style else "") or ""

            # Check embedded images inside this paragraph
            blips = child.xpath(".//*[local-name()='blip']")
            for b in blips:
                rid = b.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed")
                fname = rid_to_media.get(rid)
                if fname and (img_dir / fname).is_file():
                    fig_num += 1
                    url = f"/api/papers/{paper_id}/docx-media/{cache_key}/{fname}"
                    figures_out.append({"index": fig_num - 1, "num": fig_num, "path": fname, "caption": f"图 {fig_num}"})
                    cur_sec["blocks"].append(
                        f'<figure class="paper-figure" id="fig-{fig_num}">'
                        f'<div class="paper-fig-stage"><img class="paper-fig-img" src="{html.escape(url, quote=True)}" alt="Fig {fig_num}" loading="lazy" data-full-src="{html.escape(url, quote=True)}"></div>'
                        f'</figure>'
                    )

            if not text:
                continue
            total_chars += len(re.findall(r"[\u4e00-\u9fff]|[A-Za-z0-9]+", text))

            is_h1 = style_name.startswith("Heading 1") or style_name in ("标题 1", "Title") or re.match(r"^第[一二三四五六七八九十\d]+章\s+", text)
            is_h2 = style_name.startswith("Heading 2") or style_name in ("标题 2",)
            is_h3 = style_name.startswith("Heading 3") or style_name in ("标题 3",)

            if is_h1 and len(text) < 80:
                flush_sec()
                sec_idx += 1
                sub_idx = 0
                cur_sec = {"id": f"sec-{sec_idx}", "title": text, "short_title": text, "blocks": [], "subsections": []}
            elif is_h2 and len(text) < 90:
                sub_idx += 1
                sid = f"{cur_sec['id']}-sub-{sub_idx}"
                cur_sec["subsections"].append({"id": sid, "title": text})
                cur_sec["blocks"].append(f'<h3 class="paper-h3" id="{sid}">{html.escape(text)}</h3>')
            elif is_h3 and len(text) < 90:
                cur_sec["blocks"].append(f'<h4 class="paper-h4">{html.escape(text)}</h4>')
            else:
                cur_sec["blocks"].append(f"<p>{html.escape(text)}</p>")
        elif isinstance(child, CT_Tbl):
            tbl = Table(child, doc)
            tab_num += 1
            rows_html = []
            for r_i, row in enumerate(tbl.rows[:80]):
                tag = "th" if r_i == 0 else "td"
                tds = [f"<{tag}>{html.escape((c.text or '').strip())}</{tag}>" for c in row.cells]
                rows_html.append(f"<tr>{''.join(tds)}</tr>")
            tables_out.append({"num": tab_num, "roman": str(tab_num), "caption": f"表 {tab_num}"})
            cur_sec["blocks"].append(
                f'<div class="paper-table-card" id="tab-{tab_num}"><div class="paper-table-scroll">'
                f'<table class="paper-table"><tbody>{"".join(rows_html)}</tbody></table></div></div>'
            )

    flush_sec()
    return {
        "title": version,
        "authors": "",
        "thanks": [],
        "keywords": "",
        "sections": sections,
        "figures": figures_out,
        "tables": tables_out,
        "references": [],
        "stats": {
            "abstract_words": 0,
            "total_words": total_chars,
            "figures": len(figures_out),
            "tables": len(tables_out),
            "references": 0,
            "est_pages": max(1, round(total_chars / 750.0, 1)),
        },
        "raw_tex": "",
        "line_count": 0,
    }


def _load_review_checks():
    data = _read_json_safe(REVIEW_STATE_FILE)
    return data if isinstance(data, dict) else {}


def _save_review_checks(data: dict):
    tmp = REVIEW_STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, REVIEW_STATE_FILE)


# ---------------- HTTP API Handlers ----------------

async def papers_list_api(req):
    items = await asyncio.to_thread(list_papers)
    return web.json_response({"papers": items}, headers={"Cache-Control": "no-store"})


async def paper_detail_api(req):
    paper_id = req.match_info["paper_id"]
    version = req.query.get("version", "").strip()
    pdir, ver, all_versions = _resolve_paper_version(paper_id, version)
    tex_path = ver["tex_path"]
    kind = ver.get("kind", "latex")

    if kind == "docx":
        parsed = await asyncio.to_thread(_parse_docx_to_web, tex_path, paper_id, ver["version"])
        rounds, other_reviews = [], []
        response_files = []
        pdf_info = None
    else:
        raw_tex = await asyncio.to_thread(tex_path.read_text, encoding="utf-8", errors="replace")
        parsed = await asyncio.to_thread(_parse_latex_to_web, raw_tex, paper_id, ver["version"], ver["latex_dir"])
        rounds, other_reviews = await asyncio.to_thread(_discover_four_reviews, pdir, ver["ver_dir"], paper_id, ver["version"])
        response_files = await asyncio.to_thread(_discover_response_files, ver["ver_dir"], ver["latex_dir"])

        # Check for compiled PDF
        pdf_path = ver["latex_dir"] / "main.pdf"
        if not pdf_path.is_file():
            pdfs = sorted(
                [p for p in ver["latex_dir"].glob("*.pdf") if not p.name.startswith("fig") and "response" not in p.name.lower()],
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            pdf_path = pdfs[0] if pdfs else None

        pdf_info = None
        if pdf_path and pdf_path.is_file():
            rel = str(pdf_path.resolve().relative_to(PAPER_ROOT))
            pdf_info = {
                "name": pdf_path.name,
                "url": f"/api/papers/{paper_id}/asset?version={ver['version']}&path={rel}&raw=1&t={int(pdf_path.stat().st_mtime)}",
                "mtime": pdf_path.stat().st_mtime,
            }

    all_checks = await asyncio.to_thread(_load_review_checks)
    paper_checks = all_checks.get(paper_id, {})

    return web.json_response(
        {
            "id": paper_id,
            "kind": kind,
            "version": ver["version"],
            "versions": [v["version"] for v in all_versions],
            "venue": (rounds[0].get("venue") if rounds else "") or VENUE_HINTS.get(paper_id, ""),
            "tex_path": str(tex_path),
            "pdf": pdf_info,
            "four_reviews": rounds,
            "other_reviews": other_reviews,
            "response_files": response_files,
            "review_checks": paper_checks,
            **parsed,
        },
        headers={"Cache-Control": "no-store"},
    )


async def paper_docx_media_api(req):
    cache_key = req.match_info["cache_key"]
    fname = req.match_info["filename"]
    if not re.fullmatch(r"[a-f0-9]{16}", cache_key) or "/" in fname or "\\" in fname or ".." in fname:
        raise web.HTTPBadRequest(text="Invalid media path")
    target = (FIG_CACHE_DIR / f"docx_{cache_key}" / fname).resolve()
    if not _safe_under(FIG_CACHE_DIR, target) or not target.is_file():
        raise web.HTTPNotFound(text="Media not found")
    return web.FileResponse(target, headers={"Cache-Control": "public, max-age=3600"})


async def paper_review_check_api(req):
    if not same_origin(req):
        raise web.HTTPForbidden()
    paper_id = req.match_info["paper_id"]
    body = await req.json()
    item_key = str(body.get("key") or "").strip()[:120]
    status = str(body.get("status") or "todo").strip()
    if not item_key or status not in ("todo", "done", "rebuttal"):
        raise web.HTTPBadRequest(text="Invalid checklist parameters")
    all_checks = await asyncio.to_thread(_load_review_checks)
    pchecks = all_checks.setdefault(paper_id, {})
    if status == "todo":
        pchecks.pop(item_key, None)
    else:
        pchecks[item_key] = status
    await asyncio.to_thread(_save_review_checks, all_checks)
    return web.json_response({"ok": True, "review_checks": pchecks}, headers={"Cache-Control": "no-store"})


async def paper_backups_api(req):
    paper_id = req.match_info["paper_id"]
    version = req.query.get("version", "").strip()
    compare_name = req.query.get("compare", "").strip()
    _, ver, _ = _resolve_paper_version(paper_id, version)
    bdir = BACKUP_DIR / paper_id
    backups = []
    if bdir.is_dir():
        for bf in sorted(bdir.glob("main_*.tex"), reverse=True)[:30]:
            st = bf.stat()
            backups.append({"name": bf.name, "size": st.st_size, "mtime": st.st_mtime})

    diff_lines = None
    if compare_name:
        if "/" in compare_name or "\\" in compare_name or not compare_name.startswith("main_"):
            raise web.HTTPBadRequest(text="Invalid backup name")
        target = (bdir / compare_name).resolve()
        if not _safe_under(BACKUP_DIR, target) or not target.is_file():
            raise web.HTTPNotFound(text="Backup not found")
        old_lines = (await asyncio.to_thread(target.read_text, encoding="utf-8", errors="replace")).splitlines()
        cur_lines = (await asyncio.to_thread(ver["tex_path"].read_text, encoding="utf-8", errors="replace")).splitlines()
        diff_lines = list(difflib.unified_diff(old_lines, cur_lines, fromfile=compare_name, tofile="current main.tex", lineterm="", n=3))[:600]

    return web.json_response({"backups": backups, "diff": diff_lines}, headers={"Cache-Control": "no-store"})


async def paper_restore_api(req):
    if not same_origin(req):
        raise web.HTTPForbidden()
    paper_id = req.match_info["paper_id"]
    body = await req.json()
    version = str(body.get("version") or "").strip()
    backup_name = str(body.get("backup") or "").strip()
    if "/" in backup_name or "\\" in backup_name or not backup_name.startswith("main_"):
        raise web.HTTPBadRequest(text="Invalid backup name")
    _, ver, _ = _resolve_paper_version(paper_id, version)
    if ver.get("kind") != "latex":
        raise web.HTTPBadRequest(text="Restore only supported for LaTeX manuscripts")
    src = (BACKUP_DIR / paper_id / backup_name).resolve()
    if not _safe_under(BACKUP_DIR, src) or not src.is_file():
        raise web.HTTPNotFound(text="Backup not found")

    tex_path = ver["tex_path"]
    await asyncio.to_thread(_backup_tex, paper_id, tex_path)
    restored_tex = await asyncio.to_thread(src.read_text, encoding="utf-8", errors="replace")
    tmp_path = tex_path.with_suffix(".tex.tmp")
    await asyncio.to_thread(tmp_path.write_text, restored_tex, encoding="utf-8")
    os.replace(tmp_path, tex_path)
    parsed = await asyncio.to_thread(_parse_latex_to_web, restored_tex, paper_id, ver["version"], ver["latex_dir"])
    return web.json_response({"ok": True, "restored": backup_name, **parsed}, headers={"Cache-Control": "no-store"})


async def paper_asset_api(req):
    paper_id = req.match_info["paper_id"]
    rel_path = req.query.get("path", "").strip()
    raw_mode = req.query.get("raw", "") == "1"
    if not rel_path or ".." in Path(rel_path).parts:
        raise web.HTTPBadRequest(text="Invalid path")
    target = (PAPER_ROOT / rel_path).resolve()
    if not _safe_under(PAPER_ROOT, target) or not target.is_file():
        raise web.HTTPNotFound(text="Asset not found")

    ext = target.suffix.lower()
    if ext == ".pdf" and not raw_mode:
        try:
            png_path = await asyncio.to_thread(_convert_pdf_figure_to_png, target)
            return web.FileResponse(png_path, headers={"Cache-Control": "public, max-age=3600"})
        except Exception as e:
            raise web.HTTPInternalServerError(text=f"PDF render failed: {e}")

    headers = {"Cache-Control": "no-cache" if raw_mode else "public, max-age=3600"}
    if ext == ".svg":
        headers["Content-Type"] = "image/svg+xml"
    elif ext == ".pdf":
        headers["Content-Type"] = "application/pdf"
    elif ext == ".html":
        headers["Content-Type"] = "text/html; charset=utf-8"
    return web.FileResponse(target, headers=headers)


async def paper_preview_api(req):
    """Render unsaved LaTeX draft into web HTML without modifying disk."""
    if not same_origin(req):
        raise web.HTTPForbidden()
    paper_id = req.match_info["paper_id"]
    body = await req.json()
    version = str(body.get("version") or "").strip()
    draft_tex = body.get("tex")
    if not isinstance(draft_tex, str):
        raise web.HTTPBadRequest(text="Missing tex")
    _, ver, _ = _resolve_paper_version(paper_id, version)
    parsed = await asyncio.to_thread(_parse_latex_to_web, draft_tex, paper_id, ver["version"], ver["latex_dir"])
    return web.json_response(
        {
            "ok": True,
            "title": parsed["title"],
            "authors": parsed["authors"],
            "thanks": parsed["thanks"],
            "keywords": parsed["keywords"],
            "sections": parsed["sections"],
            "figures": parsed["figures"],
            "tables": parsed["tables"],
            "references": parsed["references"],
        },
        headers={"Cache-Control": "no-store"},
    )


async def paper_save_api(req):
    if not same_origin(req):
        raise web.HTTPForbidden()
    paper_id = req.match_info["paper_id"]
    body = await req.json()
    version = str(body.get("version") or "").strip()
    mode = str(body.get("mode") or "full").strip()
    pdir, ver, _ = _resolve_paper_version(paper_id, version)
    tex_path = ver["tex_path"]

    old_tex = await asyncio.to_thread(tex_path.read_text, encoding="utf-8", errors="replace")
    lines = old_tex.splitlines()

    if mode == "full":
        new_tex = body.get("tex")
        if not isinstance(new_tex, str) or len(new_tex.strip()) < 20:
            raise web.HTTPBadRequest(text="Invalid LaTeX content")
    elif mode == "section":
        start_line = int(body.get("start_line", 0))
        end_line = int(body.get("end_line", 0))
        new_chunk = body.get("tex")
        if not isinstance(new_chunk, str) or start_line < 1 or end_line < start_line or end_line > len(lines):
            raise web.HTTPBadRequest(text="Invalid section line range")
        new_lines = lines[:start_line - 1] + new_chunk.splitlines() + lines[end_line:]
        new_tex = "\n".join(new_lines) + ("\n" if old_tex.endswith("\n") else "")
    elif mode == "figure":
        start_line = int(body.get("start_line", 0))
        end_line = int(body.get("end_line", 0))
        width_pct = max(30, min(100, int(body.get("width_pct", 100))))
        placement = str(body.get("placement") or "!t").strip().strip("[]")
        new_caption = body.get("caption_tex")
        if start_line < 1 or end_line < start_line or end_line > len(lines):
            raise web.HTTPBadRequest(text="Invalid figure range")
        chunk = "\n".join(lines[start_line - 1:end_line])
        # Update placement
        if placement and re.fullmatch(r"[!htbpH]+", placement):
            chunk = re.sub(
                r"(\\begin\{figure\*?\})(?:\[[^\]]*\])?",
                rf"\1[{placement}]",
                chunk,
                count=1,
            )
        # Update width
        w_str = "\\textwidth" if width_pct >= 100 else f"{width_pct / 100:.2f}\\textwidth"
        if re.search(r"\\includegraphics\[[^\]]*\]", chunk):
            chunk = re.sub(
                r"(\\includegraphics\[)([^\]]*)(\])",
                lambda m: m.group(1) + (
                    re.sub(r"width\s*=\s*[^,\]]+", f"width={w_str}", m.group(2))
                    if "width=" in m.group(2)
                    else (f"width={w_str}," + m.group(2) if m.group(2).strip() else f"width={w_str}")
                ) + m.group(3),
                chunk,
                count=1,
            )
        else:
            chunk = re.sub(r"\\includegraphics\{", f"\\\\includegraphics[width={w_str}]{{", chunk, count=1)
        # Update caption if provided
        if isinstance(new_caption, str):
            cm = re.search(r"\\caption\s*(?:\[[^\]]*\])?\s*\{", chunk)
            if cm:
                _, cend = _extract_braced(chunk, cm.end() - 1)
                chunk = chunk[:cm.end()] + new_caption + chunk[cend - 1:]
        new_lines = lines[:start_line - 1] + chunk.splitlines() + lines[end_line:]
        new_tex = "\n".join(new_lines) + ("\n" if old_tex.endswith("\n") else "")
    else:
        raise web.HTTPBadRequest(text="Unsupported save mode")

    backup_path = await asyncio.to_thread(_backup_tex, paper_id, tex_path)
    tmp_path = tex_path.with_suffix(".tex.tmp")
    await asyncio.to_thread(tmp_path.write_text, new_tex, encoding="utf-8")
    os.replace(tmp_path, tex_path)

    parsed = await asyncio.to_thread(_parse_latex_to_web, new_tex, paper_id, ver["version"], ver["latex_dir"])
    return web.json_response(
        {"ok": True, "backup": Path(backup_path).name, **parsed},
        headers={"Cache-Control": "no-store"},
    )


async def paper_compile_api(req):
    if not same_origin(req):
        raise web.HTTPForbidden()
    paper_id = req.match_info["paper_id"]
    body = await req.json()
    version = str(body.get("version") or "").strip()
    _, ver, _ = _resolve_paper_version(paper_id, version)
    latex_dir = ver["latex_dir"]
    lock = _COMPILE_LOCKS.setdefault(str(latex_dir), asyncio.Lock())

    async with lock:
        t0 = time.time()
        proc = await asyncio.create_subprocess_exec(
            "latexmk", "-pdf", "-interaction=nonstopmode", "main.tex",
            cwd=str(latex_dir),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=120)
        except asyncio.TimeoutError:
            proc.kill()
            return web.json_response({"ok": False, "error": "Compilation timed out (120s)"}, status=500)

        log_text = out.decode("utf-8", errors="replace")
        elapsed = round(time.time() - t0, 1)
        pdf_path = latex_dir / "main.pdf"
        ok = (proc.returncode == 0) and pdf_path.is_file()
        pdf_url = None
        if pdf_path.is_file():
            rel = str(pdf_path.resolve().relative_to(PAPER_ROOT))
            pdf_url = f"/api/papers/{paper_id}/asset?version={ver['version']}&path={rel}&raw=1&t={int(pdf_path.stat().st_mtime)}"
        return web.json_response(
            {
                "ok": ok,
                "returncode": proc.returncode,
                "elapsed": elapsed,
                "pdf_url": pdf_url,
                "log_tail": "\n".join(log_text.splitlines()[-40:]),
            },
            headers={"Cache-Control": "no-store"},
        )
