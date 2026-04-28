"""Git history 기반 공통부/가변부 분석.

각 파일의 git 커밋 정보를 수집하여 FileMetadata에 인플레이스 주입한다.
실제 partition(공통/가변/미분류) 판정은 클라이언트(HTML/JS)에서 슬라이더 값으로
실시간 계산되므로, 여기서는 raw history만 모은다.

설계 원칙:
- git 명령 없음 / repo 접근 실패 / 타임아웃 / 파싱 실패 → 모두 조용히 fallback.
  분류 자체는 항상 성공해야 한다.
- 페이로드 폭발 방지: max_commits_per_file은 정렬 후 최신 N개만 보존.
- truncated=True인 파일은 클라이언트에서 보수적으로 variants로 처리.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from config_loader import GitAnalysisConfig, RepoMapping
from models import FileMetadata, GitCommit
from progress import ProgressDisplay


# ─────────────────────────────────────────────────────────
# 내부 자료구조
# ─────────────────────────────────────────────────────────

@dataclass
class _RepoResult:
    """단일 repo의 수집 결과."""
    repo_id: str
    mapping: RepoMapping
    # 프로젝트 루트 기준 상대경로 → 그 파일에 대한 커밋 리스트 (시간 내림차순)
    commits_by_file: dict[str, list[GitCommit]] = field(default_factory=dict)
    # 트래킹된 파일 셋 (프로젝트 루트 기준). 매핑됐지만 여기 없으면 untracked로 격하.
    tracked_files: set[str] = field(default_factory=set)
    resolved_ref: Optional[str] = None
    shallow: bool = False
    commit_count: int = 0
    warning: Optional[str] = None  # 실패 시 메시지


# ─────────────────────────────────────────────────────────
# 공개 API
# ─────────────────────────────────────────────────────────

def analyze_files(
    files: list[FileMetadata],
    project_root: str,
    git_config: GitAnalysisConfig,
    progress: ProgressDisplay,
    logger: logging.Logger,
) -> dict:
    """각 file에 git_commits / repo_id / git_truncated를 인플레이스 주입.

    반환되는 git_meta는 reporter가 JSON에 임베드한다.
    """
    started = time.monotonic()
    progress.section("Git history analysis")

    git_meta: dict = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "collection_window_days": git_config.collection_window_days,
        "default_window_days": git_config.default_window_days,
        "default_commit_threshold": git_config.default_commit_threshold,
        "repos": [],
        "warnings": [],
        "untracked_count": 0,
        "git_unavailable": False,
    }

    # 1) git 명령 사전 체크
    if not _check_git_available(logger):
        git_meta["git_unavailable"] = True
        git_meta["warnings"].append("git 명령을 찾을 수 없어 분석을 건너뜁니다")
        progress.show_git_warning("git 명령을 찾을 수 없습니다 — 모든 파일이 git-미분류로 처리됩니다")
        progress.complete_git_analysis(matched=0, untracked=len(files), warnings=1,
                                        elapsed=time.monotonic() - started)
        return git_meta

    # 2) repo별로 수집 (병렬)
    project_root_path = Path(project_root).resolve()
    progress.start_git_analysis(len(git_config.repos), len(files))

    repo_results: list[_RepoResult] = []
    with ThreadPoolExecutor(max_workers=git_config.parallel_workers) as ex:
        futures = {
            ex.submit(
                _collect_repo,
                repo_id=f"repo{i}",
                mapping=mapping,
                project_root=project_root_path,
                git_config=git_config,
                logger=logger,
            ): (i, mapping)
            for i, mapping in enumerate(git_config.repos)
        }
        for fut in as_completed(futures):
            i, mapping = futures[fut]
            try:
                result = fut.result()
            except Exception as e:  # 안전장치 — 모든 예외 흡수
                logger.warning("repo%d (%s) 분석 중 예외: %s", i, mapping.path, e)
                result = _RepoResult(
                    repo_id=f"repo{i}",
                    mapping=mapping,
                    warning=f"내부 오류: {e}",
                )
            repo_results.append(result)
            progress.update_git_repo(i + 1, len(git_config.repos),
                                      mapping.path, result.commit_count)

    # 순서 보존 (병렬 완료 순이 아니라 config 순)
    repo_results.sort(key=lambda r: int(r.repo_id.removeprefix("repo")))

    # 3) 파일에 git 정보 주입
    matched = 0
    untracked = 0
    for fm in files:
        chosen = _resolve_repo_for_file(fm.path, repo_results)
        if chosen is None:
            # 매핑 안 됨 → untracked 유지 (git_commits=None)
            untracked += 1
            continue

        repo_result = chosen
        if repo_result.warning is not None:
            # 이 repo는 실패했으므로 untracked 처리
            untracked += 1
            continue

        # 매핑은 됐으나 git에서 트래킹 안 함 → untracked로 격하
        if fm.path not in repo_result.tracked_files:
            untracked += 1
            continue

        commits = repo_result.commits_by_file.get(fm.path, [])
        # 최신순 정렬 후 truncate
        commits_sorted = sorted(commits, key=lambda c: c.date, reverse=True)
        truncated = len(commits_sorted) > git_config.max_commits_per_file
        if truncated:
            commits_sorted = commits_sorted[: git_config.max_commits_per_file]

        fm.git_commits = commits_sorted
        fm.repo_id = repo_result.repo_id
        fm.git_truncated = truncated
        matched += 1

    # 4) git_meta 채우기
    warnings_list: list[str] = []
    for r in repo_results:
        repo_entry = {
            "id": r.repo_id,
            "path": r.mapping.path,
            "repo_root": r.mapping.repo_root,
            "branch": r.mapping.branch,
            "resolved_ref": r.resolved_ref,
            "shallow": r.shallow,
            "commit_count": r.commit_count,
        }
        git_meta["repos"].append(repo_entry)
        if r.warning:
            msg = f"{r.repo_id} ({r.mapping.path}): {r.warning}"
            warnings_list.append(msg)
            progress.show_git_warning(msg)
        if r.shallow:
            msg = f"{r.repo_id} ({r.mapping.path}): shallow clone — 분석 결과가 누락될 수 있음"
            warnings_list.append(msg)
            progress.show_git_warning(msg)

    if matched == 0:
        msg = "git 매핑된 파일이 0개입니다 — 매핑 경로를 확인하세요"
        warnings_list.append(msg)
        progress.show_git_warning(msg)

    git_meta["warnings"] = warnings_list
    git_meta["untracked_count"] = untracked

    progress.complete_git_analysis(matched=matched, untracked=untracked,
                                    warnings=len(warnings_list),
                                    elapsed=time.monotonic() - started)
    return git_meta


# ─────────────────────────────────────────────────────────
# 내부 — git 명령 가용성
# ─────────────────────────────────────────────────────────

def _check_git_available(logger: logging.Logger) -> bool:
    """git --version 1회 호출. 실패하면 False."""
    if shutil.which("git") is None:
        logger.warning("git 실행파일을 PATH에서 찾을 수 없음")
        return False
    try:
        result = subprocess.run(
            ["git", "--version"],
            capture_output=True, text=True, timeout=10,
        )
        return result.returncode == 0
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError) as e:
        logger.warning("git --version 호출 실패: %s", e)
        return False


# ─────────────────────────────────────────────────────────
# 내부 — repo 단위 수집
# ─────────────────────────────────────────────────────────

def _collect_repo(
    repo_id: str,
    mapping: RepoMapping,
    project_root: Path,
    git_config: GitAnalysisConfig,
    logger: logging.Logger,
) -> _RepoResult:
    """단일 repo에 대해 git log + ls-tree 호출. 모든 실패는 warning으로 잡아서 반환."""
    result = _RepoResult(repo_id=repo_id, mapping=mapping)

    repo_root_abs = (project_root / mapping.repo_root).resolve()
    if not (repo_root_abs / ".git").exists():
        # .git이 디렉토리가 아니라 파일(submodule worktree)인 경우도 허용
        if not (repo_root_abs / ".git").is_file():
            result.warning = f".git을 찾을 수 없음: {repo_root_abs}"
            return result

    timeout = git_config.per_repo_timeout_seconds

    # resolved_ref 기록
    branch_arg = mapping.branch if mapping.branch else "HEAD"
    try:
        rev = _run_git(
            ["git", "rev-parse", "--verify", "--short", branch_arg],
            cwd=repo_root_abs, timeout=timeout, logger=logger,
        )
        result.resolved_ref = f"{rev.strip()} ({branch_arg})"
    except _GitError as e:
        result.warning = f"branch '{branch_arg}' 해석 실패: {e}"
        return result

    # shallow 감지
    try:
        out = _run_git(
            ["git", "rev-parse", "--is-shallow-repository"],
            cwd=repo_root_abs, timeout=timeout, logger=logger,
        )
        result.shallow = out.strip().lower() == "true"
    except _GitError:
        pass  # shallow 감지 실패는 치명적이지 않음

    # ls-tree로 트래킹 파일 셋 (프로젝트 루트 기준 경로)
    try:
        tree_out = _run_git(
            ["git", "ls-tree", "-r", "--name-only", "-z", branch_arg],
            cwd=repo_root_abs, timeout=timeout, logger=logger,
        )
        tracked_relative = [p for p in tree_out.split("\0") if p]
        prefix = mapping.path
        if prefix == ".":
            prefix = ""
        result.tracked_files = {
            _join_repo_path(prefix, p) for p in tracked_relative
        }
    except _GitError as e:
        result.warning = f"ls-tree 실패: {e}"
        return result

    # git log 수집
    try:
        commits_by_file = _run_git_log(
            repo_root_abs=repo_root_abs,
            branch=branch_arg,
            git_config=git_config,
            project_prefix=prefix,
            logger=logger,
        )
        result.commits_by_file = commits_by_file
        result.commit_count = sum(len(v) for v in commits_by_file.values())
    except _GitError as e:
        result.warning = f"git log 실패: {e}"
        return result

    return result


def _join_repo_path(project_prefix: str, repo_relative: str) -> str:
    """repo_root 기준 경로를 프로젝트 루트 기준으로 변환. 모두 POSIX."""
    s = repo_relative.replace("\\", "/").lstrip("./")
    if not project_prefix:
        return s
    return f"{project_prefix}/{s}"


# ─────────────────────────────────────────────────────────
# 내부 — git log 실행 + 파싱
# ─────────────────────────────────────────────────────────

# 커밋 구분자: NUL + "COMMIT" + NUL
_COMMIT_DELIM = "\x00COMMIT\x00"
# 커밋 메타 필드 구분자
_FIELD_SEP = "\x1f"


def _run_git_log(
    repo_root_abs: Path,
    branch: str,
    git_config: GitAnalysisConfig,
    project_prefix: str,
    logger: logging.Logger,
) -> dict[str, list[GitCommit]]:
    """git log를 실행하고 파일별 커밋 리스트를 반환.

    출력 포맷: <NUL>COMMIT<NUL><hash><FS><iso-date><FS><author><FS><subject>\n
              <name-status 라인들>\n
              <NUL>COMMIT<NUL>...
    """
    cmd: list[str] = [
        "git", "log",
        branch,
        f"--since={git_config.collection_window_days}.days",
        "-z",
        "--name-status",
        "-M",  # rename detect
        "-C",  # copy detect
        f"--format=%x00COMMIT%x00%H{_FIELD_SEP}%aI{_FIELD_SEP}%an{_FIELD_SEP}%s",
    ]
    if git_config.no_merges:
        cmd.append("--no-merges")
    if git_config.first_parent:
        cmd.append("--first-parent")

    logger.debug("git log 실행: %s (cwd=%s)", " ".join(cmd), repo_root_abs)

    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(repo_root_abs),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except (FileNotFoundError, OSError) as e:
        raise _GitError(f"Popen 실패: {e}") from e

    try:
        stdout, stderr = proc.communicate(timeout=git_config.per_repo_timeout_seconds)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.communicate(timeout=5)
        except Exception:  # noqa: BLE001
            pass
        raise _GitError(f"타임아웃 ({git_config.per_repo_timeout_seconds}s)")

    if proc.returncode != 0:
        raise _GitError(f"비-0 종료 코드 {proc.returncode}: {stderr.strip()[:200]}")

    return _parse_git_log_output(stdout, project_prefix, logger)


def _parse_git_log_output(
    stdout: str,
    project_prefix: str,
    logger: logging.Logger,
) -> dict[str, list[GitCommit]]:
    """git log -z --name-status 출력을 파싱."""
    commits_by_file: dict[str, list[GitCommit]] = {}

    # NUL 구분이라 split. 첫 번째 청크는 빈 문자열일 수 있음.
    chunks = stdout.split(_COMMIT_DELIM)
    for chunk in chunks:
        if not chunk.strip():
            continue
        try:
            _parse_one_commit(chunk, project_prefix, commits_by_file)
        except Exception as e:  # noqa: BLE001
            logger.debug("커밋 파싱 실패 (스킵): %s", e)
            continue

    return commits_by_file


def _parse_one_commit(
    chunk: str,
    project_prefix: str,
    commits_by_file: dict[str, list[GitCommit]],
) -> None:
    """단일 커밋 청크 파싱.

    실제 git log -z --name-status 출력 구조 (커밋 구분자 제외 청크):
        <hash><FS><date><FS><author><FS><subject>\x00\n<status1>\x00<path1>\x00...\x00\n
    또는 R/C의 경우:
        ...\x00R092\x00<old>\x00<new>\x00...

    -z 옵션은 NUL 구분이지만 첫 status 앞에 leading \\n이 존재한다.
    """
    if not chunk:
        return

    # 첫 NUL 이전 = 메타, 이후 = name-status 영역
    nul_idx = chunk.find("\x00")
    if nul_idx < 0:
        # 메타만 있고 name-status 없는 경우 (변경 없는 커밋 등) — 무시
        return
    meta_part = chunk[:nul_idx]
    rest = chunk[nul_idx + 1:]

    fields = meta_part.split(_FIELD_SEP, 3)
    if len(fields) != 4:
        return
    hash_, date_iso, author, subject = fields
    short_hash = hash_[:7]
    if len(subject) > 120:
        subject = subject[:117] + "..."
    author = author.strip()[:80]

    # rest를 NUL split, 빈 토큰 제거, 각 토큰의 leading \n/\r 제거
    tokens = [t.lstrip("\r\n") for t in rest.split("\x00")]
    tokens = [t for t in tokens if t]

    i = 0
    while i < len(tokens):
        tok = tokens[i]
        status_letter = tok[:1]

        if status_letter in ("R", "C"):
            # R/C 다음 두 토큰: old, new
            if i + 2 >= len(tokens):
                break
            old_path = tokens[i + 1]
            new_path = tokens[i + 2]
            full_new = _join_repo_path(project_prefix, new_path)
            full_old = _join_repo_path(project_prefix, old_path)
            commit = GitCommit(
                hash=short_hash, date=date_iso, author=author, subject=subject,
                rename_from=full_old if status_letter == "R" else None,
            )
            commits_by_file.setdefault(full_new, []).append(commit)
            i += 3
            continue

        if status_letter == "D":
            # 삭제 + 다음 토큰 (path) 스킵
            if i + 1 < len(tokens):
                i += 2
            else:
                i += 1
            continue

        if status_letter in ("M", "A", "T", "U"):
            if i + 1 >= len(tokens):
                break
            path = tokens[i + 1]
            full_path = _join_repo_path(project_prefix, path)
            commit = GitCommit(
                hash=short_hash, date=date_iso, author=author, subject=subject,
            )
            commits_by_file.setdefault(full_path, []).append(commit)
            i += 2
            continue

        # 알 수 없는 status — 한 토큰만 스킵하고 진행 (안전)
        i += 1


# ─────────────────────────────────────────────────────────
# 내부 — 파일→repo 매핑 (가장 긴 prefix 우선)
# ─────────────────────────────────────────────────────────

def _resolve_repo_for_file(
    file_path: str,
    repo_results: list[_RepoResult],
) -> Optional[_RepoResult]:
    """가장 긴 path prefix가 우선 (most-specific wins). 매칭 없으면 None."""
    best: Optional[_RepoResult] = None
    best_len = -1
    norm_file = file_path.replace("\\", "/").lstrip("./")
    for r in repo_results:
        prefix = r.mapping.path
        if prefix == ".":
            # 루트 매핑 — 모든 파일이 매칭 대상이지만 길이는 0으로 간주
            if best_len < 0:
                best = r
                best_len = 0
        else:
            norm_prefix = prefix.rstrip("/")
            if norm_file == norm_prefix or norm_file.startswith(norm_prefix + "/"):
                if len(norm_prefix) > best_len:
                    best = r
                    best_len = len(norm_prefix)
    return best


# ─────────────────────────────────────────────────────────
# 내부 예외
# ─────────────────────────────────────────────────────────

class _GitError(Exception):
    """내부용 — analyze_files는 이 예외를 외부로 던지지 않는다."""


def _run_git(
    cmd: list[str],
    cwd: Path,
    timeout: int,
    logger: logging.Logger,
) -> str:
    """단순 git 명령 실행 (출력 작은 명령용). 실패 시 _GitError."""
    try:
        result = subprocess.run(
            cmd,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as e:
        raise _GitError(f"타임아웃: {' '.join(cmd)}") from e
    except (FileNotFoundError, OSError) as e:
        raise _GitError(f"실행 실패: {e}") from e
    if result.returncode != 0:
        raise _GitError(f"비-0 종료 ({result.returncode}): {result.stderr.strip()[:200]}")
    return result.stdout
