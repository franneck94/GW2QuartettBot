from quartett import __main__ as main_module


def test_token_of_another_bot_is_not_used(tmp_path, monkeypatch):
    def fail(*_):
        raise AssertionError("The bot must not start")

    monkeypatch.setattr(main_module, "PROJECT_PATH", tmp_path)
    monkeypatch.setattr(main_module, "QuartettBot", fail)
    monkeypatch.setenv("DISCORD_TOKEN", "token-of-another-bot")
    monkeypatch.setenv("CARDS_DIR", str(tmp_path))
    assert main_module.main() == 1
    (tmp_path / ".env").write_text("DISCORD_TOKEN=\nCARDS_DIR=somewhere\n")
    assert main_module.main() == 1
