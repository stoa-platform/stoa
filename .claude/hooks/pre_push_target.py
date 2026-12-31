# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Print the checkout whose HEAD a Bash command (stdin) pushes; argv[1]: the session directory.

Prints nothing when nothing is pushed. Fails with a reason when the checkout or the commit cannot
be known before the command runs. A push made by a script, a Makefile or a git alias is not seen.
"""
import os
import re
import subprocess
import sys
from types import SimpleNamespace

UNKNOWN = "\0"  # shell text whose value is only known at run time
CONDITIONS = {"if", "then", "else", "elif", "do", "while", "until"}
KEYWORDS = CONDITIONS | {"{", "}", "!", "time", "command", "builtin", "exec", "export"}
MOVES_HEAD = {"am", "checkout", "cherry-pick", "commit", "filter-branch", "merge", "pull", "rebase",
              "reset", "revert", "switch", "symbolic-ref", "update-ref"}
PUSH = re.compile(r"\bgit\b[^\n;|&]*\spush\b")
HEREDOC = re.compile(r"(?<!<)<<-?[ \t]*(\\|['\"]?)([A-Za-z_][\w.-]*)['\"]?([^\n]*)\n(.*?\n)??"
                     r"[ \t]*\2(?=[ \t]*(?:\n|\Z))", re.S)
EXPANSION = r"(?P<open>\$\()|(?P<tick>`)|(?P<unknown>\$(?:\{[^}]*\}|\w+|[^\s\"'\w)]?))"
QUOTED = re.compile(rf'(?P<quote>")|{EXPANSION}|\\(?P<text1>["\\$`])|(?P<text2>[^"\\$`]+|\\)')
TOKEN = re.compile(rf"""(?P<space>[ \t]+|\\\n|(?<![^\s;&|()])\#[^\n]*)|(?P<quote>")|{EXPANSION}
    |'(?P<text1>[^']*)'|\\(?P<text2>.)|(?P<subshell>[<>]?\()|(?P<close>\))
    |(?P<redirect>\d*(?:&>|[<>])[<>|]*(?:&[\d-]+|&?))|(?P<op>&&|\|\||[;&|\n])
    |(?P<text3>[^\s;&|()<>'"\\`$]+)""", re.S | re.X)


def unsure(reason):
    sys.exit(f"Cannot tell what this push sends: {reason}.")


def git(cwd, *args):
    result = subprocess.run(["git", "-C", cwd, *args], capture_output=True)
    return os.fsdecode(result.stdout).removesuffix("\n") if result.returncode == 0 else ""


def trusted_checkout(cwd):
    # Only the hook's own repository can authorize a checkout. -z preserves literal paths.
    entries = git(".", "worktree", "list", "--porcelain", "-z").split("\0")
    registered = {
        os.path.realpath(entry.removeprefix("worktree "))
        for entry in entries if entry.startswith("worktree ")
    }
    top = cwd and git(cwd, "rev-parse", "--show-toplevel")
    if not top or "\n" in top:
        unsure("its directory is not a literal path to an existing checkout")
    top = os.path.realpath(top)
    if top not in registered:
        unsure("the checkout is not a registered worktree of this repository")
    # A stale worktree entry may now point at an unrelated repository.
    common = ("rev-parse", "--path-format=absolute", "--git-common-dir")
    trusted = git(".", *common)
    if not trusted or git(top, *common) != trusted:
        unsure("the worktree no longer belongs to this repository")
    return top


def join(cwd, path):
    path = os.path.join(cwd or "", os.path.expanduser(path))
    return path if UNKNOWN not in path and os.path.isabs(path) and os.path.isdir(path) else None


def frame(cwd, tick=False):
    """State of one (sub)shell; `maybe`: a conditional `cd` ran, `skip`: a redirection target."""
    flags = {"maybe": False, "skip": False, "quoted": False, "tick": tick}
    return SimpleNamespace(cwd=cwd, words=[], word=None, link=";", **flags)


def drop_heredoc(match):
    """Remove a here-document, unless a shell or a substitution runs a push from it."""
    line, body = match.string[:match.start()].rpartition("\n")[2] + match[3], match[4] or ""
    to_shell = re.search(r"(^|[\s|;&(/])(ba|da|z)?sh(\s|$)", line)
    if PUSH.search(body) and (to_shell or not match[1] and re.search(r"(?<!\\)(\$\(|`)", body)):
        unsure("it is in a here-document")
    return match[3]


class Scan:
    def __init__(self):
        self.pushed, self.moved, self.redirected = set(), None, False

    def run(self, text, cwd):
        """Follow the command as a shell would, with one stack entry per (sub)shell."""
        text, i, stack, f = HEREDOC.sub(drop_heredoc, text), 0, [], frame(cwd)
        while i < len(text):
            m = (QUOTED if f.quoted else TOKEN).match(text, i)
            if not m:
                break
            kind, value, i = m.lastgroup, m[m.lastgroup], m.end()
            if kind == "quote":
                f.word, f.quoted = f.word or "", not f.quoted
            elif kind.startswith("text"):
                f.word = (f.word or "") + value
            elif kind in ("space", "redirect"):
                self.end_word(f)
                f.skip |= kind == "redirect" and not re.search(r"&[\d-]+$", value)
            elif kind == "op":
                self.end_command(f, value)
            elif kind == "close" or (kind == "tick" and f.tick):
                self.end_command(f, ";")
                f = stack.pop() if stack else frame(None)  # no stack: a `case` branch
            else:
                f.word = None if value == "(" else (f.word or "") + UNKNOWN
                if kind != "unknown":
                    stack.append(f)
                    f = frame(f.cwd, kind == "tick")
        if (i < len(text) or stack or f.quoted) and PUSH.search(text):
            unsure("the command could not be parsed")
        self.end_command(f, ";")

    @staticmethod
    def end_word(f):
        if f.word is not None:
            f.words += [] if f.skip else [f.word]
            f.word, f.skip = None, False

    def end_command(self, f, after):
        self.end_word(f)
        words, f.words, f.skip = f.words, [], False
        if not words and after == "\n":  # a line break after `&&`
            return
        self.command(f, words, after)
        if f.maybe and after != "&&":
            f.cwd, f.maybe = None, False
        f.link = after

    def command(self, f, words, after):
        conditional = f.link in ("&&", "||")
        self.redirected |= any(re.match(r"--(git-dir|work-tree)|GIT_(DIR|WORK_TREE)=", w) for w in words)
        while words and (words[0] in KEYWORDS or re.match(r"\w+=", words[0])):
            conditional |= words[0] in CONDITIONS
            words = words[1:]
        name = os.path.basename(words[0]) if words else "echo"
        if {"eval", "ssh"} & {*words} and PUSH.search(" ".join(words)):
            unsure("it runs through eval or ssh")
        if name in ("cd", "pushd", "popd", "eval") and "|" not in (f.link, after) and after != "&":
            path = next((w for w in words[1:] if w == "-" or w[:1] != "-"), "~")
            f.cwd = join(f.cwd, path) if name == "cd" and path != "-" else None
            f.maybe = conditional
        elif name not in ("echo", "printf", "grep", "rg", "man"):
            for k, word in enumerate(words):  # also behind env, timeout, xargs...
                tool, rest = os.path.basename(word), words[k + 1:]
                if tool == "git" or (UNKNOWN in tool and rest[:1] == ["push"]):
                    return self.git(None if "-C" in words[:k] else f.cwd, rest)
                if tool in ("bash", "sh", "zsh", "dash"):
                    flag = next((n for n, w in enumerate(rest) if re.fullmatch(r"-\w*c", w)), len(rest))
                    self.run("".join(rest[flag + 1:flag + 2]), f.cwd)

    def git(self, cwd, args):
        while args and args[0].startswith("-"):
            if args[0] == "-C":
                cwd = join(cwd, "".join(args[1:2]))
            args = args[2 if args[0] in ("-C", "-c", "--git-dir", "--work-tree", "--namespace") else 1:]
        if args and args[0] in MOVES_HEAD:
            self.moved = args[0]
        if not args or (args[0] != "push" and UNKNOWN not in args[0]):
            return
        if self.moved:
            unsure(f"`git {self.moved}` runs first and can change the pushed commit")
        top = trusted_checkout(None if self.redirected else cwd)
        head = git(top, "rev-parse", "HEAD")
        for ref in self.sources(top, args[1:]):
            commit = UNKNOWN not in ref and git(
                top, "rev-parse", "--verify", "-q", "--end-of-options", ref + "^{commit}"
            )
            if not commit or commit != head:
                unsure("it can push something else than the commit checked out there")
        self.pushed.add(top)

    @staticmethod
    def sources(cwd, args):
        """Return the local side of each refspec. A deletion has none: HEAD is checked."""
        names, args = [], iter(args)
        repo_option = False
        for arg in args:
            if arg in ("-d", "--delete"):
                return ["HEAD"]
            if arg in ("--all", "--branches", "--mirror", "--tags", ":", "+:"):
                return [UNKNOWN]
            if arg == "--repo" or arg.startswith("--repo="):
                repo_option = True
                if arg == "--repo":
                    next(args, None)
            elif arg in ("-o", "--push-option", "--receive-pack", "--exec"):
                next(args, None)
            elif not arg.startswith("-"):
                names.append(arg.lstrip("+").split(":")[0] or "HEAD")
        config = git(cwd, "config", "--get-regexp", r"^push\.default$|^remote\..*\.(push|mirror)$")
        several = UNKNOWN in "".join(names) or re.search(r"^remote|matching$", config, re.M)
        refs = names if repo_option else names[1:]
        return refs or [UNKNOWN if several else "HEAD"]


if __name__ == "__main__":
    scan = Scan()
    scan.run(sys.stdin.read(), sys.argv[1])
    if len(scan.pushed) > 1:
        unsure("it pushes from several checkouts")
    print(*scan.pushed)
