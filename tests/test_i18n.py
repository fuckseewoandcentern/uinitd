import os

from uinitd.i18n import resolve_lang, t


def test_default_is_english(monkeypatch):
    monkeypatch.delenv("UINITD_LANG", raising=False)
    monkeypatch.setenv("LC_ALL", "C")
    monkeypatch.setenv("LANG", "C")
    monkeypatch.delenv("LC_MESSAGES", raising=False)
    monkeypatch.delenv("LANGUAGE", raising=False)
    assert resolve_lang(None) == "en"
    assert t("no_execstart") == "No ExecStart, so no service was generated"


def test_chinese_system_uses_chinese_catalog(monkeypatch):
    monkeypatch.delenv("UINITD_LANG", raising=False)
    monkeypatch.setenv("LANG", "zh_CN.UTF-8")
    assert resolve_lang(None) == "zh"
    assert "ExecStart" in t("no_execstart")
    assert "不能生成" in t("no_execstart")


def test_accept_language_selects_chinese(monkeypatch):
    monkeypatch.setenv("UINITD_LANG", "")
    monkeypatch.delenv("UINITD_LANG", raising=False)
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    assert resolve_lang("zh-CN,zh;q=0.9,en;q=0.8") == "zh"
    assert resolve_lang("en-US,en;q=0.9,zh-CN;q=0.5") == "en"


def test_explicit_lang_wins(monkeypatch):
    monkeypatch.setenv("UINITD_LANG", "en")
    monkeypatch.setenv("LANG", "zh_CN.UTF-8")
    assert resolve_lang("zh-CN") == "en"
    assert os.environ["UINITD_LANG"] == "en"
