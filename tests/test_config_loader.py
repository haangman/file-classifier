"""config_loader.py 테스트."""

from __future__ import annotations

import os
from pathlib import Path
from textwrap import dedent

import pytest

from config_loader import (
    AppConfig,
    CollectorConfig,
    GitAnalysisConfig,
    PathRule,
    RepoMapping,
    RuleConfig,
    _normalize_repo_path,
    _parse_git_analysis,
    _parse_rules,
    _resolve_llm_config,
    _validate_yaml,
    get_default_config_path,
    load_config,
)
from models import Category


MINIMAL_YAML = dedent("""
    llm:
      provider: "anthropic"
      provider_defaults:
        anthropic:
          model: "claude-sonnet-4-20250514"
          api_key_env: "TEST_API_KEY_DOES_NOT_EXIST"
    categories:
      Source: "desc"
      Vendor: "desc"
      Build: "desc"
      Config: "desc"
      Infra: "desc"
      Test: "desc"
      Asset: "desc"
      Doc: "desc"
      Others: "desc"
    rules:
      extension:
        ".png": "Asset"
      filename:
        "Makefile": "Build"
      path:
        - pattern: "src/"
          category: "Source"
    output:
      directory: "./out"
      json_filename: "r.json"
      html_filename: "r.html"
      log_filename: "r.log"
    logging:
      console_level: "INFO"
      file_level: "DEBUG"
      max_file_size: 1000
      backup_count: 1
""")


def _write(tmp: Path, name: str, content: str) -> Path:
    p = tmp / name
    p.write_text(content, encoding="utf-8")
    return p


class TestValidateYaml:
    def test_all_required_keys_pass(self):
        _validate_yaml({
            "categories": {}, "rules": {"extension": {}, "filename": {}, "path": []},
            "output": {"directory": "a", "json_filename": "b", "html_filename": "c", "log_filename": "d"},
            "logging": {},
        })

    def test_missing_top_level_key_raises(self):
        with pytest.raises(ValueError, match="필수 키 누락"):
            _validate_yaml({"categories": {}, "rules": {}, "output": {}})

    def test_missing_rules_subkey_raises(self):
        with pytest.raises(ValueError, match="rules 하위"):
            _validate_yaml({
                "categories": {}, "rules": {"extension": {}},
                "output": {"directory": "a", "json_filename": "b", "html_filename": "c", "log_filename": "d"},
                "logging": {},
            })

    def test_missing_output_subkey_raises(self):
        with pytest.raises(ValueError, match="output 하위"):
            _validate_yaml({
                "categories": {}, "rules": {"extension": {}, "filename": {}, "path": []},
                "output": {"directory": "a"},
                "logging": {},
            })


class TestResolveLLMConfig:
    def test_provider_defaults_apply(self):
        raw = {
            "llm": {
                "provider": "anthropic",
                "provider_defaults": {
                    "anthropic": {
                        "model": "test-model",
                        "api_key_env": "NONEXISTENT_ENV",
                        "batch_size": 42,
                    }
                }
            }
        }
        cfg = _resolve_llm_config(raw, None)
        assert cfg.provider == "anthropic"
        assert cfg.model == "test-model"
        assert cfg.batch_size == 42

    def test_yaml_overrides_defaults(self):
        raw = {
            "llm": {
                "provider": "anthropic",
                "model": "custom-model",
                "provider_defaults": {"anthropic": {"model": "default-model"}},
            }
        }
        cfg = _resolve_llm_config(raw, None)
        assert cfg.model == "custom-model"

    def test_cli_overrides_yaml(self):
        raw = {
            "llm": {
                "provider": "anthropic",
                "model": "yaml-model",
                "provider_defaults": {"anthropic": {"model": "default-model"}},
            }
        }
        cfg = _resolve_llm_config(raw, {"provider": "anthropic", "model": "cli-model"})
        assert cfg.model == "cli-model"

    def test_api_key_priority_cli_over_yaml_over_env(self, monkeypatch):
        monkeypatch.setenv("MY_TEST_KEY", "env-key")
        raw = {
            "llm": {
                "provider": "anthropic",
                "api_key": "yaml-key",
                "provider_defaults": {
                    "anthropic": {"model": "m", "api_key_env": "MY_TEST_KEY"}
                },
            }
        }
        # CLI 우선
        cfg = _resolve_llm_config(raw, {"api_key": "cli-key"})
        assert cfg.api_key == "cli-key"

        # YAML 우선 (CLI 없음)
        cfg = _resolve_llm_config(raw, None)
        assert cfg.api_key == "yaml-key"

        # 환경변수 (YAML/CLI 없음)
        raw["llm"]["api_key"] = None
        cfg = _resolve_llm_config(raw, None)
        assert cfg.api_key == "env-key"

    def test_missing_model_raises(self):
        raw = {"llm": {"provider": "unknown_provider"}}
        with pytest.raises(ValueError, match="모델이 설정되지 않음"):
            _resolve_llm_config(raw, None)


class TestParseRules:
    def test_extension_and_filename(self):
        rules = _parse_rules({
            "extension": {".png": "Asset"},
            "filename": {"Makefile": "Build"},
            "path": [],
        })
        assert rules.extension[".png"] is Category.ASSET
        assert rules.filename["Makefile"] is Category.BUILD

    def test_extension_is_lowercased(self):
        rules = _parse_rules({
            "extension": {".PNG": "Asset"},
            "filename": {},
            "path": [],
        })
        assert ".png" in rules.extension
        assert ".PNG" not in rules.extension

    def test_path_rule_with_exclude_extensions(self):
        rules = _parse_rules({
            "extension": {},
            "filename": {},
            "path": [
                {"pattern": "docs/", "category": "Doc",
                 "exclude_extensions": [".py", ".JS"]},
            ],
        })
        pr = rules.path[0]
        assert isinstance(pr, PathRule)
        assert pr.pattern == "docs/"
        assert pr.category is Category.DOC
        # exclude_extensions는 소문자화
        assert ".py" in pr.exclude_extensions
        assert ".js" in pr.exclude_extensions

    def test_path_rule_without_exclude_extensions_has_empty_list(self):
        rules = _parse_rules({
            "extension": {},
            "filename": {},
            "path": [{"pattern": "src/", "category": "Source"}],
        })
        assert rules.path[0].exclude_extensions == []

    def test_filename_pattern_compiles_regex(self):
        rules = _parse_rules({
            "extension": {},
            "filename": {},
            "path": [],
            "filename_pattern": [
                {"pattern": r"^Dockerfile\..+$", "category": "Infra"},
            ],
        })
        regex, cat = rules.filename_pattern[0]
        assert regex.match("Dockerfile.prod")
        assert cat is Category.INFRA

    def test_invalid_category_raises_with_valid_list(self):
        with pytest.raises(ValueError, match="알 수 없는 카테고리"):
            _parse_rules({
                "extension": {".png": "NotACategory"},
                "filename": {},
                "path": [],
            })

    def test_invalid_regex_raises(self):
        with pytest.raises(ValueError, match="정규식 오류"):
            _parse_rules({
                "extension": {},
                "filename": {},
                "path": [],
                "filename_pattern": [{"pattern": "[invalid(", "category": "Infra"}],
            })


class TestLoadConfig:
    def test_minimal_yaml_loads_ok(self, tmp_path):
        cfg_path = _write(tmp_path, "cfg.yaml", MINIMAL_YAML)
        cfg = load_config(str(cfg_path))
        assert isinstance(cfg, AppConfig)
        assert cfg.llm.provider == "anthropic"
        assert cfg.llm.model == "claude-sonnet-4-20250514"
        assert cfg.config_path == str(cfg_path.resolve())

    def test_missing_file_raises(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            load_config(str(tmp_path / "nope.yaml"))

    def test_invalid_yaml_raises(self, tmp_path):
        cfg_path = _write(tmp_path, "bad.yaml", "key: [unclosed\n")
        with pytest.raises(ValueError, match="YAML 파싱 실패"):
            load_config(str(cfg_path))

    def test_cli_overrides_applied(self, tmp_path):
        cfg_path = _write(tmp_path, "cfg.yaml", MINIMAL_YAML)
        cfg = load_config(str(cfg_path), {
            "verbose": True,
            "skip_llm": True,
            "skip_verify": True,
            "output": "./custom-out",
            "include_ignored": True,
        })
        assert cfg.verbose is True
        assert cfg.skip_llm is True
        assert cfg.skip_verify is True
        assert cfg.output.directory == "./custom-out"
        assert cfg.collector.skip_ignored_directories is False

    def test_default_config_yaml_loads(self):
        """저장소의 config_default.yaml이 스키마에 맞는지 스모크 테스트."""
        path = Path(__file__).resolve().parent.parent / "config_default.yaml"
        cfg = load_config(str(path))
        assert cfg.llm.provider == "anthropic"
        # path rule에 exclude_extensions가 실제로 로드되는지 확인
        docs_rule = next((r for r in cfg.rules.path if r.pattern == "docs/"), None)
        assert docs_rule is not None
        assert ".py" in docs_rule.exclude_extensions


class TestParseGitAnalysis:
    def test_missing_section_returns_disabled_default(self):
        cfg = _parse_git_analysis(None)
        assert isinstance(cfg, GitAnalysisConfig)
        assert cfg.enabled is False
        assert cfg.repos == []
        assert cfg.is_active is False

    def test_repos_empty_means_inactive_even_if_enabled(self):
        cfg = _parse_git_analysis({"enabled": True, "repos": []})
        assert cfg.enabled is True
        assert cfg.is_active is False  # repos 비면 비활성

    def test_basic_repo_mapping_parses(self):
        cfg = _parse_git_analysis({
            "enabled": True,
            "repos": [
                {"path": ".", "repo_root": ".", "branch": "main"},
                {"path": "frontend/", "repo_root": "frontend/", "branch": None},
            ],
        })
        assert cfg.is_active is True
        assert len(cfg.repos) == 2
        assert cfg.repos[0].path == "."
        assert cfg.repos[0].branch == "main"
        assert cfg.repos[1].path == "frontend"  # 후행 / 제거
        assert cfg.repos[1].branch is None

    def test_path_normalization(self):
        cfg = _parse_git_analysis({
            "enabled": True,
            "repos": [
                {"path": "./sub/dir/", "repo_root": "sub\\dir"},
            ],
        })
        # 선두 ./, 후행 /, 백슬래시 모두 정규화
        assert cfg.repos[0].path == "sub/dir"
        assert cfg.repos[0].repo_root == "sub/dir"

    def test_duplicate_path_raises(self):
        with pytest.raises(ValueError, match="중복된 path"):
            _parse_git_analysis({
                "enabled": True,
                "repos": [
                    {"path": "frontend/"},
                    {"path": "frontend"},  # 정규화 후 동일
                ],
            })

    def test_default_window_exceeds_collection_raises(self):
        with pytest.raises(ValueError, match="이하여야 함"):
            _parse_git_analysis({
                "enabled": True,
                "repos": [{"path": "."}],
                "collection_window_days": 30,
                "default_window_days": 60,
            })

    def test_zero_threshold_raises(self):
        with pytest.raises(ValueError, match="default_commit_threshold"):
            _parse_git_analysis({
                "enabled": True,
                "repos": [{"path": "."}],
                "default_commit_threshold": 0,
            })

    def test_repo_without_path_raises(self):
        with pytest.raises(ValueError, match="path 필요"):
            _parse_git_analysis({"enabled": True, "repos": [{"repo_root": "."}]})

    def test_repo_root_defaults_to_path(self):
        cfg = _parse_git_analysis({
            "enabled": True,
            "repos": [{"path": "frontend/"}],
        })
        assert cfg.repos[0].repo_root == "frontend"

    def test_options_have_defaults(self):
        cfg = _parse_git_analysis({"enabled": True, "repos": [{"path": "."}]})
        assert cfg.collection_window_days == 365
        assert cfg.default_window_days == 30
        assert cfg.default_commit_threshold == 5
        assert cfg.max_commits_per_file == 500
        assert cfg.no_merges is True
        assert cfg.first_parent is False
        assert cfg.per_repo_timeout_seconds == 60
        assert cfg.parallel_workers == 4

    def test_parallel_workers_at_least_one(self):
        cfg = _parse_git_analysis({
            "enabled": True,
            "repos": [{"path": "."}],
            "parallel_workers": 0,
        })
        assert cfg.parallel_workers == 1


class TestNormalizeRepoPath:
    def test_empty_returns_dot(self):
        assert _normalize_repo_path("") == "."
        assert _normalize_repo_path("   ") == "."

    def test_strip_leading_dot_slash(self):
        assert _normalize_repo_path("./foo") == "foo"

    def test_strip_trailing_slash(self):
        assert _normalize_repo_path("foo/") == "foo"

    def test_keeps_root(self):
        assert _normalize_repo_path(".") == "."
        assert _normalize_repo_path("./") == "."

    def test_backslash_to_forward(self):
        assert _normalize_repo_path("foo\\bar") == "foo/bar"


class TestLoadConfigGitOverrides:
    def test_skip_git_cli_override(self, tmp_path):
        cfg_path = _write(tmp_path, "cfg.yaml", MINIMAL_YAML)
        cfg = load_config(str(cfg_path), {"skip_git": True})
        assert cfg.skip_git is True

    def test_git_window_days_cli_override(self, tmp_path):
        cfg_path = _write(tmp_path, "cfg.yaml", MINIMAL_YAML + "\ngit_analysis:\n  enabled: true\n  repos:\n    - path: .\n  collection_window_days: 365\n  default_window_days: 30\n")
        cfg = load_config(str(cfg_path), {"git_window_days": 90})
        assert cfg.git_analysis.default_window_days == 90

    def test_git_window_days_exceeds_collection_raises(self, tmp_path):
        cfg_path = _write(tmp_path, "cfg.yaml", MINIMAL_YAML + "\ngit_analysis:\n  enabled: true\n  repos:\n    - path: .\n  collection_window_days: 30\n  default_window_days: 10\n")
        with pytest.raises(ValueError, match="collection_window_days"):
            load_config(str(cfg_path), {"git_window_days": 100})

    def test_git_commit_threshold_cli_override(self, tmp_path):
        cfg_path = _write(tmp_path, "cfg.yaml", MINIMAL_YAML + "\ngit_analysis:\n  enabled: true\n  repos:\n    - path: .\n")
        cfg = load_config(str(cfg_path), {"git_commit_threshold": 20})
        assert cfg.git_analysis.default_commit_threshold == 20


class TestGetDefaultConfigPath:
    def test_finds_file_classifier_yaml_in_cwd(self, tmp_path, monkeypatch):
        target = tmp_path / "file-classifier.yaml"
        target.write_text("x", encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        assert get_default_config_path() == str(target)

    def test_falls_back_to_program_dir(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        result = get_default_config_path()
        assert result.endswith("config_default.yaml")
