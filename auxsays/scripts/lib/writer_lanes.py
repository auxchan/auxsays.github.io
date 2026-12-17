"""Which workflows write to main, and which paths they own. Read from the workflow files themselves.

A collection or ingest lane commits its output with automation_writeback.py, which rebases the
lane's commit onto main before it pushes. If a pull request that edits one of those same files is
merged while the lane is running, the rebase conflicts and the lane drops its whole cycle (the
writeback reports upstream_advanced, then rebase_conflict, and pushes nothing). guarded_merge.py
uses this module to refuse such a merge while a writer is in flight.

Nothing here is a hand copy. The writer set and the owned paths are derived on every call from
.github/workflows/*.yml:
  * a WRITER is a workflow whose executed shell runs automation_writeback.py, or a workflow in the
    shared main-writeback concurrency group;
  * an OWNED path is anything matched by an `--allow` of a writeback invocation, as the writeback's
    own argument parser reads it (comments stripped quote-aware, continuations joined, shlex-split),
    and matched with the writeback's own path matcher.
A workflow file that cannot be read or parsed raises: an unreadable lane is never "no lane".
"""
from __future__ import annotations

import importlib.util
import re
import shlex
import sys
from dataclasses import dataclass
from pathlib import Path

WRITEBACK_SCRIPT = "automation_writeback.py"
WRITER_GROUP = "auxsays-main-writeback"
WRITEBACK_LIB = Path(__file__).resolve().parent / WRITEBACK_SCRIPT
DEFAULT_WORKFLOWS = Path(__file__).resolve().parents[3] / ".github" / "workflows"
WORKFLOW_PREFIX = ".github/workflows/"


@dataclass(frozen=True)
class WriterLanes:
    """workflows: repo-relative workflow paths of every writer. allow: every --allow, with the
    workflow that declares it."""
    workflows: frozenset
    allow: tuple  # ((workflow path, pattern), ...)

    def patterns(self) -> list[str]:
        return sorted({p for _wf, p in self.allow})

    def owners(self, path: str) -> list[str]:
        """The writer workflows whose --allow matches ``path`` (sorted; [] when none)."""
        aw = _load_writeback()
        return sorted({wf for wf, p in self.allow if aw._matches_any(path, [p])})


_WRITEBACK = None


def _load_writeback():
    global _WRITEBACK
    if _WRITEBACK is None:
        spec = importlib.util.spec_from_file_location("auxsays_writer_lanes_writeback", WRITEBACK_LIB)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"cannot load {WRITEBACK_LIB}")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod  # dataclasses resolve annotations through sys.modules
        spec.loader.exec_module(mod)
        _WRITEBACK = mod
    return _WRITEBACK


def strip_shell_comments(text: str) -> str:
    """Drop `#` comments, respecting quotes, so prose that mentions a flag never counts as one."""
    out: list[str] = []
    for line in text.splitlines():
        buf: list[str] = []
        quote: str | None = None
        i = 0
        while i < len(line):
            ch = line[i]
            if quote:
                buf.append(ch)
                if ch == quote:
                    quote = None
                elif ch == "\\" and quote == '"' and i + 1 < len(line):
                    buf.append(line[i + 1])
                    i += 1
            elif ch in "'\"":
                quote = ch
                buf.append(ch)
            elif ch == "#" and (not buf or buf[-1].isspace()):
                break
            else:
                buf.append(ch)
            i += 1
        kept = "".join(buf).rstrip()
        if kept.strip():
            out.append(kept)
    return "\n".join(out)


def writeback_argvs(doc: dict, script: str = WRITEBACK_SCRIPT) -> list[list[str]]:
    """The argument list of every executed invocation of ``script`` in one parsed workflow."""
    found = []
    for job in (doc.get("jobs") or {}).values():
        for step in ((job or {}).get("steps") or []):
            body = step.get("run") if isinstance(step, dict) else None
            if not isinstance(body, str):
                continue
            joined = re.sub(r"\\\n\s*", " ", strip_shell_comments(body))
            for line in joined.splitlines():
                if script not in line:
                    continue
                tokens = shlex.split(line)
                at = [i for i, t in enumerate(tokens) if t.endswith(script)]
                if not at:
                    raise ValueError(f"{script} named but not invoked: {line.strip()[:160]}")
                found.append(tokens[at[0] + 1:])
    return found


def _group(doc: dict, job: dict | None = None) -> str:
    conc = (job if job is not None else doc).get("concurrency")
    if isinstance(conc, dict):
        conc = conc.get("group")
    return str(conc or "").strip()


def writer_lanes(workflows_dir: Path = DEFAULT_WORKFLOWS) -> WriterLanes:
    import yaml  # the gate's only third-party import, and only here

    parser = _load_writeback().build_parser()
    files = sorted(Path(workflows_dir).glob("*.yml")) + sorted(Path(workflows_dir).glob("*.yaml"))
    if not files:
        raise RuntimeError(f"no workflow files under {workflows_dir}")
    writers: set[str] = set()
    allow: list[tuple[str, str]] = []
    for path in files:
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            raise RuntimeError(f"{path.name} is not a workflow mapping")
        rel = WORKFLOW_PREFIX + path.name
        groups = {_group(doc)} | {_group(doc, j) for j in (doc.get("jobs") or {}).values() if isinstance(j, dict)}
        if WRITER_GROUP in groups:
            writers.add(rel)
        for argv in writeback_argvs(doc):
            try:
                args, _unknown = parser.parse_known_args(argv)
            except SystemExit as exc:  # argparse exits on a malformed list; that is not "no lane"
                raise RuntimeError(f"{path.name}: unparseable writeback arguments") from exc
            writers.add(rel)
            allow.extend((rel, a.replace("\\", "/")) for a in args.allow)
    if not allow:
        raise RuntimeError(f"no writeback --allow found under {workflows_dir}")
    return WriterLanes(workflows=frozenset(writers), allow=tuple(sorted(set(allow))))
