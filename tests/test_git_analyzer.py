"""git_analyzer.py 테스트.

실제 임시 git repo를 만들어 e2e로 검증한다 (subprocess 모킹만으로는
NUL 파서/Windows 경로 정규화 등을 못 잡기 때문).
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from config_loader import GitAnalysisConfig, RepoMapping
from git_analyzer import (
    _join_repo_path,
    _parse_git_log_output,
    _resolve_repo_for_file,
    _RepoResult,
    analyze_files,
)
from models import FileMetadata
from progress import ProgressDisplay


# ─────────────────────────────────────────────────────────
# 헬퍼
# ─────────────────────────────────────────────────────────

def _git(cwd: Path, *args: str) -> None:
    """테스트용 git 명령 실행."""
    env = os.environ.copy()
    env["GIT_AUTHOR_NAME"] = "Test User"
    env["GIT_AUTHOR_EMAIL"] = "test@example.com"
    env["GIT_COMMITTER_NAME"] = "Test User"
    env["GIT_COMMITTER_EMAIL"] = "test@example.com"
    subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        check=True,
        capture_output=True,
        env=env,
    )


def _init_repo(repo_dir: Path) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    _git(repo_dir, "init", "-b", "main")
    _git(repo_dir, "config", "user.email", "test@example.com")
    _git(repo_dir, "config", "user.name", "Test User")
    _git(repo_dir, "config", "commit.gpgsign", "false")


def _commit(repo_dir: Path, file_path: str, content: str, message: str,
            date: str = "2026-04-20T10:00:00+00:00") -> None:
    """파일 작성 + add + commit (지정 날짜)."""
    target = repo_dir / file_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    _git(repo_dir, "add", file_path)
    env = os.environ.copy()
    env["GIT_AUTHOR_DATE"] = date
    env["GIT_COMMITTER_DATE"] = date
    env["GIT_AUTHOR_NAME"] = "Test User"
    env["GIT_AUTHOR_EMAIL"] = "test@example.com"
    env["GIT_COMMITTER_NAME"] = "Test User"
    env["GIT_COMMITTER_EMAIL"] = "test@example.com"
    subprocess.run(
        ["git", "commit", "-m", message],
        cwd=str(repo_dir),
        check=True,
        capture_output=True,
        env=env,
    )


def _make_filemetadata(path: str) -> FileMetadata:
    return FileMetadata(
        path=path,
        filename=Path(path).name,
        extension=Path(path).suffix,
        size_bytes=10,
        preview_lines=[],
        directory=str(Path(path).parent).replace("\\", "/"),
        is_binary=False,
    )


def _silent_progress() -> ProgressDisplay:
    """stdout을 삼키는 ProgressDisplay (테스트 출력 클린)."""
    import io
    p = ProgressDisplay(verbose=False, stream=io.StringIO())
    p.start()
    return p


def _has_git() -> bool:
    """테스트 실행 환경에 git이 있는지."""
    try:
        subprocess.run(["git", "--version"], capture_output=True, check=True)
        return True
    except (FileNotFoundError, subprocess.CalledProcessError):
        return False


pytestmark = pytest.mark.skipif(not _has_git(), reason="git이 PATH에 없음")


# ─────────────────────────────────────────────────────────
# 단위 테스트 — 헬퍼 함수
# ─────────────────────────────────────────────────────────

class TestJoinRepoPath:
    def test_root_prefix(self):
        assert _join_repo_path("", "src/main.py") == "src/main.py"

    def test_subfolder_prefix(self):
        assert _join_repo_path("frontend", "src/App.tsx") == "frontend/src/App.tsx"

    def test_backslash_normalized(self):
        assert _join_repo_path("frontend", "src\\App.tsx") == "frontend/src/App.tsx"


class TestResolveRepoForFile:
    def _mk_result(self, path: str) -> _RepoResult:
        return _RepoResult(
            repo_id=f"r-{path}",
            mapping=RepoMapping(path=path, repo_root=path, branch=None),
        )

    def test_root_mapping_matches_anything(self):
        results = [self._mk_result(".")]
        chosen = _resolve_repo_for_file("src/main.py", results)
        assert chosen is not None
        assert chosen.mapping.path == "."

    def test_most_specific_wins(self):
        results = [self._mk_result("."), self._mk_result("frontend")]
        chosen = _resolve_repo_for_file("frontend/src/App.tsx", results)
        assert chosen is not None
        assert chosen.mapping.path == "frontend"

    def test_no_match_returns_none(self):
        results = [self._mk_result("frontend")]
        chosen = _resolve_repo_for_file("backend/main.py", results)
        assert chosen is None

    def test_prefix_must_be_directory_boundary(self):
        """frontend/ 매핑이 frontend2/file.py를 잡으면 안 됨."""
        results = [self._mk_result("frontend")]
        chosen = _resolve_repo_for_file("frontend2/file.py", results)
        assert chosen is None


class TestParseGitLogOutput:
    def test_empty_output(self):
        result = _parse_git_log_output("", "", logging.getLogger("test"))
        assert result == {}

    def test_single_commit_single_file(self):
        # 실제 git log -z --name-status 출력 형식:
        # \x00COMMIT\x00<hash>\x1f<date>\x1f<author>\x1f<subject>\x00\n<status>\x00<path>\x00
        out = (
            "\x00COMMIT\x00"
            "abc1234567890\x1f2026-04-20T10:00:00+00:00\x1fAlice\x1ffix bug"
            "\x00\nM\x00src/main.py\x00"
        )
        result = _parse_git_log_output(out, "", logging.getLogger("test"))
        assert "src/main.py" in result
        assert len(result["src/main.py"]) == 1
        c = result["src/main.py"][0]
        assert c.hash == "abc1234"
        assert c.author == "Alice"
        assert c.subject == "fix bug"

    def test_rename_creates_rename_from(self):
        out = (
            "\x00COMMIT\x00"
            "ab1\x1f2026-04-20T10:00:00+00:00\x1fAlice\x1frename file"
            "\x00\nR092\x00old/foo.py\x00new/foo.py\x00"
        )
        result = _parse_git_log_output(out, "", logging.getLogger("test"))
        assert "new/foo.py" in result
        assert "old/foo.py" not in result
        c = result["new/foo.py"][0]
        assert c.rename_from == "old/foo.py"

    def test_deletion_ignored(self):
        out = (
            "\x00COMMIT\x00"
            "ab1\x1f2026-04-20T10:00:00+00:00\x1fAlice\x1fremove"
            "\x00\nD\x00old/foo.py\x00"
        )
        result = _parse_git_log_output(out, "", logging.getLogger("test"))
        assert result == {}  # 삭제는 무시

    def test_long_subject_trimmed(self):
        long_subj = "x" * 200
        out = (
            f"\x00COMMIT\x00ab1\x1f2026-04-20T10:00:00+00:00\x1fAlice\x1f{long_subj}"
            "\x00\nM\x00foo.py\x00"
        )
        result = _parse_git_log_output(out, "", logging.getLogger("test"))
        c = result["foo.py"][0]
        assert len(c.subject) == 120
        assert c.subject.endswith("...")

    def test_project_prefix_applied(self):
        out = (
            "\x00COMMIT\x00ab1\x1f2026-04-20T10:00:00+00:00\x1fAlice\x1ffix"
            "\x00\nM\x00src/main.py\x00"
        )
        result = _parse_git_log_output(out, "frontend", logging.getLogger("test"))
        assert "frontend/src/main.py" in result

    def test_multiple_commits_same_file(self):
        out = (
            "\x00COMMIT\x00"
            "ab1\x1f2026-04-21T10:00:00+00:00\x1fAlice\x1fsecond"
            "\x00\nM\x00hot.py\x00"
            "\x00COMMIT\x00"
            "ab2\x1f2026-04-20T10:00:00+00:00\x1fAlice\x1ffirst"
            "\x00\nA\x00hot.py\x00"
        )
        result = _parse_git_log_output(out, "", logging.getLogger("test"))
        assert "hot.py" in result
        assert len(result["hot.py"]) == 2


# ─────────────────────────────────────────────────────────
# 통합 테스트 — 실제 git repo 사용
# ─────────────────────────────────────────────────────────

class TestSingleRepoIntegration:
    def test_single_repo_matches_files(self, tmp_path):
        repo = tmp_path / "proj"
        _init_repo(repo)
        _commit(repo, "src/main.py", "print('a')", "first")
        _commit(repo, "src/main.py", "print('b')", "second")
        _commit(repo, "README.md", "# hi", "docs")

        files = [
            _make_filemetadata("src/main.py"),
            _make_filemetadata("README.md"),
        ]
        cfg = GitAnalysisConfig(
            enabled=True,
            repos=[RepoMapping(path=".", repo_root=".", branch="main")],
            collection_window_days=3650,
        )
        meta = analyze_files(files, str(repo), cfg, _silent_progress(),
                              logging.getLogger("test"))

        assert meta["git_unavailable"] is False
        assert files[0].repo_id == "repo0"
        assert files[0].git_commits is not None
        assert len(files[0].git_commits) == 2
        assert files[1].git_commits is not None
        assert len(files[1].git_commits) == 1

    def test_untracked_file_stays_untracked(self, tmp_path):
        repo = tmp_path / "proj"
        _init_repo(repo)
        _commit(repo, "tracked.py", "x", "first")

        files = [
            _make_filemetadata("tracked.py"),
            _make_filemetadata("untracked.py"),  # 디스크에는 없음
        ]
        cfg = GitAnalysisConfig(
            enabled=True,
            repos=[RepoMapping(path=".", repo_root=".", branch="main")],
            collection_window_days=3650,
        )
        meta = analyze_files(files, str(repo), cfg, _silent_progress(),
                              logging.getLogger("test"))

        assert files[0].git_commits is not None
        assert files[1].git_commits is None  # 트래킹 안 됨 → untracked
        assert files[1].repo_id is None
        assert meta["untracked_count"] == 1

    def test_unmapped_file_is_untracked(self, tmp_path):
        repo = tmp_path / "proj"
        _init_repo(repo)
        _commit(repo, "frontend/x.js", "x", "first")

        # 매핑은 frontend만, 그러나 파일은 backend에 있음
        files = [_make_filemetadata("backend/y.py")]
        cfg = GitAnalysisConfig(
            enabled=True,
            repos=[RepoMapping(path="frontend", repo_root="frontend", branch="main")],
            collection_window_days=3650,
        )
        meta = analyze_files(files, str(repo), cfg, _silent_progress(),
                              logging.getLogger("test"))

        # frontend repo 자체는 .git이 없어서 warning 처리됨
        assert files[0].git_commits is None
        assert meta["untracked_count"] >= 1


class TestRenameTracking:
    def test_rename_attached_to_new_path(self, tmp_path):
        repo = tmp_path / "proj"
        _init_repo(repo)
        _commit(repo, "old.py", "x = 1\ny = 2\nz = 3\n", "initial")
        # rename
        (repo / "old.py").rename(repo / "new.py")
        _git(repo, "add", "-A")
        env = os.environ.copy()
        env["GIT_AUTHOR_DATE"] = "2026-04-21T10:00:00+00:00"
        env["GIT_COMMITTER_DATE"] = "2026-04-21T10:00:00+00:00"
        env["GIT_AUTHOR_NAME"] = "Test User"
        env["GIT_AUTHOR_EMAIL"] = "test@example.com"
        env["GIT_COMMITTER_NAME"] = "Test User"
        env["GIT_COMMITTER_EMAIL"] = "test@example.com"
        subprocess.run(
            ["git", "commit", "-m", "rename old to new"],
            cwd=str(repo), check=True, capture_output=True, env=env,
        )

        files = [_make_filemetadata("new.py")]
        cfg = GitAnalysisConfig(
            enabled=True,
            repos=[RepoMapping(path=".", repo_root=".", branch="main")],
            collection_window_days=3650,
        )
        analyze_files(files, str(repo), cfg, _silent_progress(),
                      logging.getLogger("test"))

        commits = files[0].git_commits or []
        rename_commits = [c for c in commits if c.rename_from is not None]
        assert len(rename_commits) >= 1
        assert any(c.rename_from == "old.py" for c in rename_commits)


class TestMaxCommitsTruncate:
    def test_truncate_flag_set_when_exceeds(self, tmp_path):
        repo = tmp_path / "proj"
        _init_repo(repo)
        for i in range(7):
            _commit(repo, "hot.py", f"v{i}\n", f"change {i}",
                    date=f"2026-04-{20 + i:02d}T10:00:00+00:00")

        files = [_make_filemetadata("hot.py")]
        cfg = GitAnalysisConfig(
            enabled=True,
            repos=[RepoMapping(path=".", repo_root=".", branch="main")],
            collection_window_days=3650,
            max_commits_per_file=3,
        )
        analyze_files(files, str(repo), cfg, _silent_progress(),
                      logging.getLogger("test"))

        assert files[0].git_truncated is True
        assert len(files[0].git_commits or []) == 3
        # 최신순 정렬 확인
        dates = [c.date for c in (files[0].git_commits or [])]
        assert dates == sorted(dates, reverse=True)


class TestNoMergesOption:
    def test_no_merges_excludes_merge_commits(self, tmp_path):
        repo = tmp_path / "proj"
        _init_repo(repo)
        _commit(repo, "main.py", "v1", "main commit",
                date="2026-04-20T10:00:00+00:00")
        # 분기 만들기
        _git(repo, "checkout", "-b", "feature")
        _commit(repo, "main.py", "v2", "feature commit",
                date="2026-04-21T10:00:00+00:00")
        _git(repo, "checkout", "main")
        # 머지 커밋 강제 (--no-ff)
        env = os.environ.copy()
        env["GIT_AUTHOR_DATE"] = "2026-04-22T10:00:00+00:00"
        env["GIT_COMMITTER_DATE"] = "2026-04-22T10:00:00+00:00"
        env["GIT_AUTHOR_NAME"] = "Test User"
        env["GIT_AUTHOR_EMAIL"] = "test@example.com"
        env["GIT_COMMITTER_NAME"] = "Test User"
        env["GIT_COMMITTER_EMAIL"] = "test@example.com"
        subprocess.run(
            ["git", "merge", "--no-ff", "feature", "-m", "merge"],
            cwd=str(repo), check=True, capture_output=True, env=env,
        )

        files = [_make_filemetadata("main.py")]

        # no_merges=True (기본)
        cfg_no = GitAnalysisConfig(
            enabled=True,
            repos=[RepoMapping(path=".", repo_root=".", branch="main")],
            collection_window_days=3650,
            no_merges=True,
        )
        analyze_files(files, str(repo), cfg_no, _silent_progress(),
                      logging.getLogger("test"))
        no_merge_count = len(files[0].git_commits or [])

        # no_merges=False
        files2 = [_make_filemetadata("main.py")]
        cfg_yes = GitAnalysisConfig(
            enabled=True,
            repos=[RepoMapping(path=".", repo_root=".", branch="main")],
            collection_window_days=3650,
            no_merges=False,
        )
        analyze_files(files2, str(repo), cfg_yes, _silent_progress(),
                      logging.getLogger("test"))
        with_merge_count = len(files2[0].git_commits or [])

        # no_merges=False이면 더 많아야 함 (머지 커밋이 main.py를 건드리는 경우)
        assert with_merge_count >= no_merge_count


class TestMultiRepoIntegration:
    def test_subfolder_repo_mapping(self, tmp_path):
        """프로젝트 루트 + frontend 하위에 별도 repo."""
        proj = tmp_path / "proj"
        proj.mkdir()
        # 루트 repo
        _init_repo(proj)
        _commit(proj, "backend/api.py", "x", "backend init")
        # frontend 별도 repo
        front = proj / "frontend"
        _init_repo(front)
        _commit(front, "App.tsx", "x", "front init")

        files = [
            _make_filemetadata("backend/api.py"),
            _make_filemetadata("frontend/App.tsx"),
        ]
        cfg = GitAnalysisConfig(
            enabled=True,
            repos=[
                RepoMapping(path=".", repo_root=".", branch="main"),
                RepoMapping(path="frontend", repo_root="frontend", branch="main"),
            ],
            collection_window_days=3650,
        )
        meta = analyze_files(files, str(proj), cfg, _silent_progress(),
                              logging.getLogger("test"))

        # most-specific-wins: frontend/App.tsx는 frontend repo에서 잡혀야 함
        assert files[1].repo_id == "repo1"
        # backend는 루트 repo에서
        assert files[0].repo_id == "repo0"
        assert len(meta["repos"]) == 2


class TestErrorFallbacks:
    def test_missing_repo_root_warns_but_continues(self, tmp_path):
        cfg = GitAnalysisConfig(
            enabled=True,
            repos=[RepoMapping(path="nope", repo_root="nope", branch="main")],
            collection_window_days=30,
        )
        files = [_make_filemetadata("nope/x.py")]
        meta = analyze_files(files, str(tmp_path), cfg, _silent_progress(),
                              logging.getLogger("test"))
        assert files[0].git_commits is None
        assert any(".git" in w or "찾을 수 없음" in w for w in meta["warnings"])

    def test_git_unavailable(self, tmp_path):
        cfg = GitAnalysisConfig(
            enabled=True,
            repos=[RepoMapping(path=".", repo_root=".", branch="main")],
        )
        files = [_make_filemetadata("x.py")]
        with patch("git_analyzer._check_git_available", return_value=False):
            meta = analyze_files(files, str(tmp_path), cfg, _silent_progress(),
                                  logging.getLogger("test"))
        assert meta["git_unavailable"] is True
        assert files[0].git_commits is None

    def test_invalid_branch_warns(self, tmp_path):
        repo = tmp_path / "proj"
        _init_repo(repo)
        _commit(repo, "x.py", "x", "first")
        cfg = GitAnalysisConfig(
            enabled=True,
            repos=[RepoMapping(path=".", repo_root=".", branch="nonexistent-branch")],
            collection_window_days=30,
        )
        files = [_make_filemetadata("x.py")]
        meta = analyze_files(files, str(repo), cfg, _silent_progress(),
                              logging.getLogger("test"))
        assert any("nonexistent-branch" in w for w in meta["warnings"])
        assert files[0].git_commits is None  # 분석 실패 → untracked


class TestGitMetaFields:
    def test_meta_includes_repos_and_defaults(self, tmp_path):
        repo = tmp_path / "proj"
        _init_repo(repo)
        _commit(repo, "x.py", "x", "first")
        cfg = GitAnalysisConfig(
            enabled=True,
            repos=[RepoMapping(path=".", repo_root=".", branch="main")],
            collection_window_days=365,
            default_window_days=30,
            default_commit_threshold=5,
        )
        meta = analyze_files([_make_filemetadata("x.py")], str(repo), cfg,
                              _silent_progress(), logging.getLogger("test"))
        assert meta["collection_window_days"] == 365
        assert meta["default_window_days"] == 30
        assert meta["default_commit_threshold"] == 5
        assert "generated_at" in meta
        assert len(meta["repos"]) == 1
        assert meta["repos"][0]["resolved_ref"] is not None
