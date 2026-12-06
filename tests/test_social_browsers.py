import json
from pathlib import Path
import pytest

from cliper.social_browsers import (
    BROWSER_PROFILES,
    SUPPORTED_PLATFORMS,
    default_social_config,
    ensure_browser_profiles,
    get_profiles_status,
    load_social_config,
    resolve_profile,
    save_social_config,
)


def test_browser_profiles_constants():
    assert len(BROWSER_PROFILES) == 5
    assert BROWSER_PROFILES == ("bro-1", "bro-2", "bro-3", "bro-4", "bro-5")
    assert set(SUPPORTED_PLATFORMS) == {"instagram", "twitter", "tiktok"}


def test_ensure_browser_profiles(cfg):
    profiles = ensure_browser_profiles(cfg)
    assert len(profiles) == 5
    for p in BROWSER_PROFILES:
        assert p in profiles
        assert profiles[p].is_dir()
        assert (cfg.data_dir / "browsers" / p).is_dir()


def test_social_config_defaults_and_persistence(tmp_path):
    cfg_data = default_social_config()
    assert len(cfg_data["profiles"]) == 5
    for p in BROWSER_PROFILES:
        assert "instagram" in cfg_data["profiles"][p]
        assert "twitter" in cfg_data["profiles"][p]
        assert "tiktok" in cfg_data["profiles"][p]

    # Save and reload
    cfg_data["profiles"]["bro-2"]["instagram"]["handle"] = "test_creator"
    save_social_config(cfg_data, root=tmp_path)

    loaded = load_social_config(root=tmp_path)
    assert loaded["profiles"]["bro-2"]["instagram"]["handle"] == "test_creator"


def test_resolve_profile_precedence(tmp_path):
    # Setup mock config with handles
    cfg_data = default_social_config()
    cfg_data["profiles"]["bro-1"]["instagram"]["handle"] = "account_one"
    cfg_data["profiles"]["bro-3"]["twitter"]["handle"] = "twitter_three"
    cfg_data["profiles"]["bro-5"]["tiktok"]["handle"] = "tiktok_five"
    save_social_config(cfg_data, root=tmp_path)

    # 1. Explicit payload profile
    assert resolve_profile("instagram", "anyone", {"profile": "bro-4"}, root=tmp_path) == "bro-4"

    # 2. Explicit bro-N account
    assert resolve_profile("tiktok", "bro-2", {}, root=tmp_path) == "bro-2"

    # 3. Numeric alias
    assert resolve_profile("twitter", "3", {}, root=tmp_path) == "bro-3"
    assert resolve_profile("instagram", "acc5", {}, root=tmp_path) == "bro-5"

    # 4. Handle matching configured account
    assert resolve_profile("instagram", "@account_one", {}, root=tmp_path) == "bro-1"
    assert resolve_profile("twitter", "twitter_three", {}, root=tmp_path) == "bro-3"
    assert resolve_profile("tiktok", "tiktok_five", {}, root=tmp_path) == "bro-5"

    # 5. Default fallback
    assert resolve_profile("instagram", "unconfigured_handle", {}, root=tmp_path) == "bro-1"
    assert resolve_profile("tiktok", "", {}, root=tmp_path) == "bro-1"


def test_get_profiles_status(cfg, tmp_path):
    statuses = get_profiles_status(cfg, root=tmp_path)
    assert len(statuses) == 5
    for s in statuses:
        assert s["profile"] in BROWSER_PROFILES
        assert "is_locked" in s
        assert "size_mb" in s
        assert "instagram" in s
        assert "twitter" in s
        assert "tiktok" in s
