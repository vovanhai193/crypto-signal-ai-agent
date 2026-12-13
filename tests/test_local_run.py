from scripts.local_run import _build_system_prompt
from shared.config import load_config


def test_system_prompt_includes_skill_content_and_timeframes():
    cfg = load_config("config/config.yaml")
    prompt = _build_system_prompt(cfg)
    assert "trend-pullback" in prompt
    # Một câu đặc trưng chỉ có trong SKILL.md thật, không phải agent tự bịa ra.
    assert "SL phải nằm ở nơi mà nếu giá chạm tới" in prompt
    preset = cfg.timeframes.presets[cfg.timeframes.active]
    assert preset.htf in prompt and preset.ltf in prompt
