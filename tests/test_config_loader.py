"""config_loader.py 테스트 (신 YAML 스키마)."""

from __future__ import annotations

import os
from pathlib import Path
from textwrap import dedent

import pytest

from config_loader import (
    AppConfig,
    CategoryDefinition,
    CategoryRules,
    CollectorConfig,
    GitAnalysisConfig,
    PathRule,
    PromptTemplates,
    RepoMapping,
    RuleMeta,
    _auto_color,
    _detect_legacy_format,
    _normalize_repo_path,
    _parse_categories,
    _parse_git_analysis,
    _parse_prompts,
    _parse_rule_meta,
    _resolve_llm_config,
    _validate_yaml,
    get_default_config_path,
    load_config,
)
from models import CategorySpec


MINIMAL_YAML = dedent("""
    llm:
      provider: "anthropic"
      provider_defaults:
        anthropic:
          model: "claude-sonnet-4-20250514"
          api_key_env: "TEST_API_KEY_DOES_NOT_EXIST"
    categories:
      - name: "Source"
        description: "src code"
        rules:
          paths:
            - pattern: "src/"
      - name: "Others"
        description: "fallback"
    fallback_category: "Others"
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


# ─────────────────────────────────────────────────────────
# 검증 + 옛 형식 감지
# ─────────────────────────────────────────────────────────

class TestValidateYaml:
    def _ok_raw(self):
        return {
            "categories": [{"name": "X"}],
            "fallback_category": "X",
            "output": {"directory": "a", "json_filename": "b",
                        "html_filename": "c", "log_filename": "d"},
            "logging": {},
        }

    def test_all_required_keys_pass(self):
        _validate_yaml(self._ok_raw())

    def test_missing_top_level_key_raises(self):
        raw = self._ok_raw()
        del raw["fallback_category"]
        with pytest.raises(ValueError, match="필수 키 누락"):
            _validate_yaml(raw)

    def test_categories_must_be_nonempty_list(self):
        raw = self._ok_raw()
        raw["categories"] = []
        with pytest.raises(ValueError, match="비어 있지 않은 list"):
            _validate_yaml(raw)

    def test_missing_output_subkey_raises(self):
        raw = self._ok_raw()
        raw["output"] = {"directory": "a"}
        with pytest.raises(ValueError, match="output 하위"):
            _validate_yaml(raw)


class TestDetectLegacyFormat:
    def test_legacy_categories_dict_detected(self):
        msg = _detect_legacy_format({"categories": {"Source": "desc"}})
        assert msg is not None
        assert "dict" in msg

    def test_legacy_global_rules_detected(self):
        msg = _detect_legacy_format({
            "categories": [],
            "rules": {"extension": {".py": "Source"}},
        })
        assert msg is not None
        assert "글로벌" in msg

    def test_legacy_source_extensions_detected(self):
        msg = _detect_legacy_format({
            "categories": [],
            "rules": {"source_extensions": [".py"]},
        })
        assert msg is not None

    def test_new_format_returns_none(self):
        raw = {
            "categories": [{"name": "X", "rules": {}}],
            "fallback_category": "X",
        }
        assert _detect_legacy_format(raw) is None

    def test_load_config_rejects_legacy_yaml_with_helpful_message(self, tmp_path):
        legacy = dedent("""
            categories:
              Source: "desc"
              Others: "desc"
            rules:
              extension:
                ".py": "Source"
              filename: {}
              path: []
            output:
              directory: "."
              json_filename: "r.json"
              html_filename: "r.html"
              log_filename: "r.log"
            logging: {}
        """)
        p = _write(tmp_path, "old.yaml", legacy)
        with pytest.raises(ValueError) as exc:
            load_config(str(p))
        msg = str(exc.value)
        assert "옛 YAML 형식" in msg
        assert "init-config" in msg


# ─────────────────────────────────────────────────────────
# LLM 설정
# ─────────────────────────────────────────────────────────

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
        cfg = _resolve_llm_config(raw, {"api_key": "cli-key"})
        assert cfg.api_key == "cli-key"
        cfg = _resolve_llm_config(raw, None)
        assert cfg.api_key == "yaml-key"
        raw["llm"]["api_key"] = None
        cfg = _resolve_llm_config(raw, None)
        assert cfg.api_key == "env-key"

    def test_missing_model_raises(self):
        raw = {"llm": {"provider": "unknown_provider"}}
        with pytest.raises(ValueError, match="모델이 설정되지 않음"):
            _resolve_llm_config(raw, None)


# ─────────────────────────────────────────────────────────
# 카테고리 파싱
# ─────────────────────────────────────────────────────────

class TestParseCategories:
    def test_minimal_category(self):
        defs = _parse_categories([{"name": "X", "description": "d"}])
        assert len(defs) == 1
        assert defs[0].spec.name == "X"
        assert defs[0].spec.description == "d"
        assert defs[0].spec.color.startswith("#")  # 자동 채움
        assert defs[0].rules.extensions == []
        assert defs[0].rules.paths == []

    def test_explicit_color_used(self):
        defs = _parse_categories([{"name": "X", "color": "#abcdef"}])
        assert defs[0].spec.color == "#abcdef"

    def test_invalid_color_format_raises(self):
        with pytest.raises(ValueError, match="#RRGGBB"):
            _parse_categories([{"name": "X", "color": "red"}])

    def test_auto_color_for_missing(self):
        defs = _parse_categories([{"name": "A"}, {"name": "B"}, {"name": "C"}])
        colors = [d.spec.color for d in defs]
        # 모두 자동 — 서로 다른 색이어야 한다
        assert len(set(colors)) == 3

    def test_explicit_color_does_not_collide_with_auto(self):
        """명시된 색은 그대로 두고, 미지정 슬롯에 자동 배정."""
        defs = _parse_categories([
            {"name": "A", "color": "#ff0000"},
            {"name": "B"},  # 자동
        ])
        assert defs[0].spec.color == "#ff0000"
        assert defs[1].spec.color != "#ff0000"

    def test_duplicate_name_raises(self):
        with pytest.raises(ValueError, match="중복된 name"):
            _parse_categories([{"name": "X"}, {"name": "X"}])

    def test_missing_name_raises(self):
        with pytest.raises(ValueError, match="name"):
            _parse_categories([{"description": "no name"}])

    def test_rules_parsing(self):
        defs = _parse_categories([{
            "name": "Source",
            "rules": {
                "extensions": [".PY", ".js"],   # 소문자화 확인
                "filenames": ["main.py"],
                "filename_patterns": [r"^src_.+\.go$"],
                "paths": [
                    {"pattern": "src/"},
                    {"pattern": "lib/", "exclude_extensions": [".MD"]},
                ],
            },
        }])
        r = defs[0].rules
        assert ".py" in r.extensions and ".js" in r.extensions
        assert r.filenames == ["main.py"]
        assert r.filename_patterns[0].match("src_main.go")
        assert len(r.paths) == 2
        assert r.paths[1].exclude_extensions == [".md"]  # 소문자화

    def test_invalid_filename_pattern_raises(self):
        with pytest.raises(ValueError, match="정규식"):
            _parse_categories([{
                "name": "X",
                "rules": {"filename_patterns": ["[invalid("]},
            }])

    def test_examples_and_counter_examples(self):
        defs = _parse_categories([{
            "name": "X",
            "examples": ["a.py", "b.py"],
            "counter_examples": ["c.py"],
        }])
        assert defs[0].spec.examples == ("a.py", "b.py")
        assert defs[0].spec.counter_examples == ("c.py",)


class TestParseRuleMeta:
    def test_default_when_missing(self):
        m = _parse_rule_meta(None)
        assert m.generated_code_patterns == []

    def test_patterns_loaded(self):
        m = _parse_rule_meta({"generated_code_patterns": ["AUTO-GENERATED", "DO NOT EDIT"]})
        assert m.generated_code_patterns == ["AUTO-GENERATED", "DO NOT EDIT"]


class TestParsePrompts:
    def test_default_when_missing(self):
        p = _parse_prompts(None)
        assert p.classify_system == ""
        assert p.classify_user == ""
        assert p.verify_system == ""
        assert p.verify_user == ""

    def test_full_loaded(self):
        p = _parse_prompts({
            "classify": {
                "system_prompt": "sys-c",
                "user_prompt_template": "user-c",
            },
            "verify": {
                "system_prompt": "sys-v",
                "user_prompt_template": "user-v",
            },
        })
        assert p.classify_system == "sys-c"
        assert p.classify_user == "user-c"
        assert p.verify_system == "sys-v"
        assert p.verify_user == "user-v"


class TestAutoColor:
    def test_returns_hex_color(self):
        c = _auto_color(0, 9)
        assert c.startswith("#")
        assert len(c) == 7

    def test_distinct_for_different_indexes(self):
        colors = {_auto_color(i, 9) for i in range(9)}
        assert len(colors) == 9

    def test_handles_total_zero(self):
        c = _auto_color(0, 0)
        assert c.startswith("#")


# ─────────────────────────────────────────────────────────
# load_config 통합
# ─────────────────────────────────────────────────────────

class TestLoadConfig:
    def test_minimal_yaml_loads_ok(self, tmp_path):
        cfg_path = _write(tmp_path, "cfg.yaml", MINIMAL_YAML)
        cfg = load_config(str(cfg_path))
        assert isinstance(cfg, AppConfig)
        assert cfg.llm.provider == "anthropic"
        assert cfg.config_path == str(cfg_path.resolve())
        assert cfg.category_names() == ["Source", "Others"]
        assert cfg.fallback_category == "Others"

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
        """저장소의 config_default.yaml이 신 스키마에 맞는지 스모크 테스트."""
        path = Path(__file__).resolve().parent.parent / "config_default.yaml"
        cfg = load_config(str(path))
        assert cfg.llm.provider == "anthropic"
        # 9개 기본 카테고리가 모두 있다
        names = cfg.category_names()
        for n in ["Source", "Vendor", "Build", "Config", "Infra",
                   "Test", "Asset", "Doc", "Others"]:
            assert n in names, f"{n} 누락"
        # fallback이 Others
        assert cfg.fallback_category == "Others"
        # 룰이 카테고리별로 분배되어 있다
        source_def = next(c for c in cfg.categories if c.spec.name == "Source")
        assert any(p.pattern == "src/" for p in source_def.rules.paths)
        # 색이 채워져 있다
        for c in cfg.categories:
            assert c.spec.color.startswith("#")
        # generated_code_patterns가 rule_meta로 옮겨져 있다
        assert len(cfg.rule_meta.generated_code_patterns) > 0
        # prompts 섹션이 로드된다
        assert "분류" in cfg.prompts.classify_system
        assert "검증" in cfg.prompts.verify_system

    def test_fallback_category_must_exist(self, tmp_path):
        bad = MINIMAL_YAML.replace('fallback_category: "Others"',
                                    'fallback_category: "DoesNotExist"')
        cfg_path = _write(tmp_path, "cfg.yaml", bad)
        with pytest.raises(ValueError, match="fallback_category"):
            load_config(str(cfg_path))


# ─────────────────────────────────────────────────────────
# git_analysis (기존 테스트 유지)
# ─────────────────────────────────────────────────────────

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
        assert cfg.is_active is False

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
        assert cfg.repos[1].path == "frontend"
        assert cfg.repos[1].branch is None

    def test_path_normalization(self):
        cfg = _parse_git_analysis({
            "enabled": True,
            "repos": [
                {"path": "./sub/dir/", "repo_root": "sub\\dir"},
            ],
        })
        assert cfg.repos[0].path == "sub/dir"
        assert cfg.repos[0].repo_root == "sub/dir"

    def test_duplicate_path_raises(self):
        with pytest.raises(ValueError, match="중복된 path"):
            _parse_git_analysis({
                "enabled": True,
                "repos": [
                    {"path": "frontend/"},
                    {"path": "frontend"},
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
        cfg_path = _write(tmp_path, "cfg.yaml", MINIMAL_YAML + dedent("""
            git_analysis:
              enabled: true
              repos:
                - path: "."
              collection_window_days: 365
              default_window_days: 30
        """))
        cfg = load_config(str(cfg_path), {"git_window_days": 90})
        assert cfg.git_analysis.default_window_days == 90

    def test_git_window_days_exceeds_collection_raises(self, tmp_path):
        cfg_path = _write(tmp_path, "cfg.yaml", MINIMAL_YAML + dedent("""
            git_analysis:
              enabled: true
              repos:
                - path: "."
              collection_window_days: 30
              default_window_days: 10
        """))
        with pytest.raises(ValueError, match="collection_window_days"):
            load_config(str(cfg_path), {"git_window_days": 100})

    def test_git_commit_threshold_cli_override(self, tmp_path):
        cfg_path = _write(tmp_path, "cfg.yaml", MINIMAL_YAML + dedent("""
            git_analysis:
              enabled: true
              repos:
                - path: "."
        """))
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
