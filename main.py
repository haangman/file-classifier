"""CLI 엔트리포인트 (plan.md §12). 전체 파이프라인 오케스트레이션."""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path
from typing import IO, Optional


def ensure_utf8_streams() -> None:
    """Windows cp949 등 비-UTF8 콘솔에서도 이모지 출력이 깨지지 않도록 재구성.
    실패 시 errors='replace'로 안전한 대체."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        encoding = (getattr(stream, "encoding", "") or "").lower()
        if encoding in ("utf-8", "utf8"):
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass

from collector import collect_files
from config_loader import AppConfig, get_default_config_path, load_config
from git_analyzer import analyze_files as analyze_git_files
from llm_classifier import classify_by_llm, verify_path_classifications
from llm_providers import create_provider
from logger import setup_logging
from models import ClassificationMethod, ClassificationResult, Confidence
from progress import ProgressDisplay
from reporter import generate_report
from rule_classifier import classify_by_rules


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="소프트웨어 프로젝트 파일 자동 분류기",
    )
    parser.add_argument("project_root", nargs="?", default=None,
                        help="분류할 프로젝트 루트 경로")
    parser.add_argument("-c", "--config", default=None, help="설정 파일 경로")
    parser.add_argument("-o", "--output", default=None, help="출력 디렉토리")
    parser.add_argument("--skip-llm", action="store_true", help="LLM 단계 건너뛰기")
    parser.add_argument("--skip-verify", action="store_true",
                        help="경로 분류 LLM 검증 건너뛰기")
    parser.add_argument("--provider", default=None,
                        help="LLM 프로바이더 (anthropic|openai|gemini|ollama)")
    parser.add_argument("--model", default=None, help="모델명")
    parser.add_argument("--api-key", default=None, help="API 키")
    parser.add_argument("--base-url", default=None, help="API 엔드포인트 URL")
    parser.add_argument("--batch-size", type=int, default=None, help="배치 크기")
    parser.add_argument("--include-ignored", action="store_true",
                        help="무시 디렉토리 포함")
    parser.add_argument("--skip-git", action="store_true",
                        help="git history 분석 건너뛰기")
    parser.add_argument("--git-window-days", type=int, default=None,
                        help="HTML 슬라이더 N의 초기값 (default_window_days 오버라이드)")
    parser.add_argument("--git-commit-threshold", type=int, default=None,
                        help="HTML 슬라이더 K의 초기값 (default_commit_threshold 오버라이드)")
    parser.add_argument("--verbose", action="store_true", help="상세 모드")
    parser.add_argument("--init-config", action="store_true",
                        help="기본 설정 파일 생성 후 종료")
    parser.add_argument("--interactive", action="store_true",
                        help="--init-config과 함께 사용 시 프로바이더·모델·batch_size 등을 "
                             "대화형으로 묻고 적용")
    return parser


def _cli_overrides(args: argparse.Namespace) -> dict:
    overrides = {
        "verbose": args.verbose,
        "skip_llm": args.skip_llm,
        "skip_verify": args.skip_verify,
        "skip_git": args.skip_git,
        "include_ignored": args.include_ignored,
        "project_root": args.project_root or "",
    }
    for key in ("provider", "model", "api_key", "base_url", "batch_size", "output"):
        val = getattr(args, key.replace("-", "_"))
        if val is not None:
            overrides[key] = val
    if args.git_window_days is not None:
        overrides["git_window_days"] = args.git_window_days
    if args.git_commit_threshold is not None:
        overrides["git_commit_threshold"] = args.git_commit_threshold
    return overrides


def init_config_file(target_dir: Path) -> Path:
    """프로그램 디렉토리의 config_default.yaml을 target_dir/file-classifier.yaml로 복사."""
    src = Path(__file__).resolve().parent / "config_default.yaml"
    dest = target_dir / "file-classifier.yaml"
    shutil.copy(str(src), str(dest))
    return dest


_VALID_PROVIDERS = ("anthropic", "openai", "gemini", "ollama", "claude_cli")


def _ask(prompt: str, default: Optional[str] = None,
         input_fn=input, output: IO[str] = sys.stdout) -> str:
    """기본값을 표시하고 입력을 받는다. 빈 입력은 기본값."""
    label = f"{prompt} [{default}]: " if default is not None else f"{prompt}: "
    output.write(label)
    output.flush()
    raw = input_fn()
    raw = (raw or "").strip()
    return raw if raw else (default or "")


def run_interactive_wizard(dest: Path, input_fn=input,
                           output: IO[str] = sys.stdout) -> None:
    """대화형으로 provider/model/batch_size를 묻고 dest YAML에 적용한다.

    YAML을 텍스트로 직접 치환해 주석·키 순서를 보존한다.
    """
    output.write("\n📝 설정 마법사 — 핵심 항목을 묻고 file-classifier.yaml에 적용합니다.\n")
    output.write("   (Enter 키만 눌러 기본값 유지)\n\n")
    output.flush()

    # 프로바이더
    while True:
        provider = _ask(
            f"LLM 프로바이더 ({' / '.join(_VALID_PROVIDERS)})",
            default="anthropic", input_fn=input_fn, output=output,
        ).lower()
        if provider in _VALID_PROVIDERS:
            break
        output.write(f"   알 수 없는 프로바이더: '{provider}'.\n")
        output.flush()

    # 모델
    model = _ask("모델명 (빈값=프로바이더 기본)", default="",
                 input_fn=input_fn, output=output)

    # batch_size
    while True:
        bs_raw = _ask("배치 크기 (정수, 빈값=기본)", default="",
                      input_fn=input_fn, output=output)
        if not bs_raw:
            batch_size: Optional[int] = None
            break
        try:
            batch_size = int(bs_raw)
            if batch_size > 0:
                break
            output.write("   양의 정수를 입력해 주세요.\n")
        except ValueError:
            output.write("   숫자가 아닙니다.\n")
        output.flush()

    text = dest.read_text(encoding="utf-8")
    text = re.sub(
        r'^(\s*provider:\s*)"[^"]*"',
        rf'\1"{provider}"',
        text, count=1, flags=re.MULTILINE,
    )
    if model:
        text = re.sub(
            r'^(\s*model:\s*)(?:null|"[^"]*")',
            rf'\1"{model}"',
            text, count=1, flags=re.MULTILINE,
        )
    if batch_size is not None:
        text = re.sub(
            r'^(\s*batch_size:\s*)(?:null|\d+)',
            rf'\g<1>{batch_size}',
            text, count=1, flags=re.MULTILINE,
        )
    dest.write_text(text, encoding="utf-8")
    output.write(f"\n✅ 설정이 적용되었습니다: {dest}\n")
    output.flush()


def run(args: argparse.Namespace) -> int:
    """종료 코드 반환."""
    if args.init_config:
        dest = init_config_file(Path.cwd())
        print(f"✅ 설정 파일을 생성했습니다: {dest}")
        if args.interactive:
            run_interactive_wizard(dest)
        return 0

    if not args.project_root:
        print("오류: project_root가 필요합니다. --help 참고.", file=sys.stderr)
        return 1

    project_root = Path(args.project_root).resolve()
    if not project_root.exists():
        print(f"오류: project_root를 찾을 수 없음: {project_root}", file=sys.stderr)
        return 1

    config_path = args.config or get_default_config_path()
    try:
        config: AppConfig = load_config(config_path, _cli_overrides(args))
    except (FileNotFoundError, ValueError) as e:
        print(f"오류: 설정 로드 실패 — {e}", file=sys.stderr)
        return 1

    try:
        Path(config.output.directory).mkdir(parents=True, exist_ok=True)
    except OSError as e:
        print(f"오류: 출력 디렉토리 생성 실패 — {e}", file=sys.stderr)
        return 1

    logger = setup_logging(config.logging, config.output, verbose=args.verbose)
    progress = ProgressDisplay(verbose=args.verbose)
    progress.start()

    # 1. 수집
    progress.section("Collecting files")
    try:
        files = collect_files(str(project_root), config.collector, progress, logger)
    except (FileNotFoundError, NotADirectoryError) as e:
        logger.error(f"파일 수집 실패: {e}")
        print(f"오류: {e}", file=sys.stderr)
        return 1

    if not files:
        print("분류할 파일이 없습니다.", file=sys.stderr)
        return 0

    # 1.5. Git history 분석 (설정에 매핑이 있고 --skip-git이 아닐 때만)
    git_meta: Optional[dict] = None
    if config.git_analysis.is_active and not config.skip_git:
        try:
            git_meta = analyze_git_files(
                files, str(project_root), config.git_analysis, progress, logger,
            )
        except Exception as e:  # noqa: BLE001 — git 실패는 절대 분류를 막아선 안 됨
            logger.warning("git_analyzer 예외 흡수: %s", e)
            git_meta = None
    else:
        logger.info("git_analysis 비활성 (skip_git=%s, is_active=%s)",
                    config.skip_git, config.git_analysis.is_active)

    # 2. 룰 분류
    progress.section("Rule-based classification")
    high_confidence, medium_confidence, unclassified = classify_by_rules(
        files, config.categories, config.rule_meta, progress, logger,
    )

    # 3. LLM 준비
    provider = None
    provider_info: Optional[dict] = None
    needs_llm = (medium_confidence and not config.skip_llm and not config.skip_verify) \
        or (unclassified and not config.skip_llm)

    if needs_llm:
        try:
            provider = create_provider(config.llm)
        except (ImportError, ValueError) as e:
            print(f"오류: LLM 프로바이더 초기화 실패 — {e}", file=sys.stderr)
            return 1
        provider_info = {
            "provider": provider.provider_name,
            "model": provider.model_name,
        }

    # 4. LLM 검증
    verification_stats: Optional[dict] = None
    if medium_confidence:
        if config.skip_llm or config.skip_verify:
            # medium 유지하여 확정
            verified = list(medium_confidence)
            logger.info(f"LLM 검증 건너뜀: medium {len(verified)}개 그대로 확정")
        else:
            progress.section("Verifying path-based classifications")
            verified = verify_path_classifications(
                provider, medium_confidence, config, progress, logger,
            )
            confirmed = sum(
                1 for r in verified
                if r.method is ClassificationMethod.RULE_PATH_VERIFIED
            )
            reclassified = sum(
                1 for r in verified
                if r.method is ClassificationMethod.LLM_RECLASSIFIED
            )
            verification_stats = {
                "total": len(verified),
                "confirmed": confirmed,
                "reclassified": reclassified,
            }
    else:
        verified = []

    # 5. LLM 분류
    llm_results: list[ClassificationResult] = []
    if unclassified:
        if config.skip_llm:
            # 모두 fallback_category/low/needs-review
            logger.info(f"LLM 분류 건너뜀: 미매칭 {len(unclassified)}개 → "
                        f"{config.fallback_category}")
            from llm_classifier import make_fallback_result
            llm_results = [
                make_fallback_result(f, "LLM 건너뜀", config.fallback_category)
                for f in unclassified
            ]
        else:
            progress.section(
                f"LLM classification ({provider.provider_name} / {provider.model_name})"
            )
            classified_context = high_confidence + verified
            llm_results = classify_by_llm(
                provider, unclassified, config, classified_context, progress, logger,
            )

    # 6. 병합 + 레포트
    all_results = high_confidence + verified + llm_results
    progress.section("Generating reports")
    generate_report(
        all_results, str(project_root), config, verification_stats, progress, logger,
        git_meta=git_meta,
    )

    # 7. 요약
    progress.show_summary(
        results=all_results,
        provider_info=provider_info,
        config_path=config.config_path,
        verification_stats=verification_stats,
        category_order=config.category_names(),
    )
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    ensure_utf8_streams()
    parser = build_parser()
    args = parser.parse_args(argv)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
