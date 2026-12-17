"""End-to-end Playwright tests for speaking answers in text mode.

Tests both server-side STT (with ``STT_PROVIDER=fake`` + a stubbed browser
``MediaRecorder``) and browser Web Speech STT (``STT_PROVIDER=browser`` + a
stubbed ``webkitSpeechRecognition`` verifying per-tag and reverse-card language
switching). Nothing external is called.
"""
import json
import re
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Page, expect

from src.extensions import db
from src.models import Card, Tag
from tests.e2e.conftest import _login


def _log_lines(app):
    path = Path(app.config["JUDGE_LOG_PATH"])
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines()]


@pytest.fixture
def stt_e2e_config(app):
    keys = ("STT_PROVIDER", "STT_LANGUAGE", "STT_REVERSE_LANGUAGE", "STT_TAGS")
    saved = {k: app.config.get(k) for k in keys}
    yield app.config
    app.config.update(saved)


FAKE_MEDIA_RECORDER_INIT = """
(() => {
  window.__nextVoicePayload = 'FAKE_STT:';
  window.__tracksStopped = 0;
  window.__getUserMediaCalls = 0;

  navigator.mediaDevices = navigator.mediaDevices || {};
  navigator.mediaDevices.getUserMedia = async () => {
    window.__getUserMediaCalls += 1;
    return {
      getTracks() {
        return [{
          stop() { window.__tracksStopped += 1; }
        }];
      }
    };
  };

  class StubMediaRecorder {
    static isTypeSupported(mime) {
      return mime === 'audio/webm;codecs=opus' || mime === 'audio/mp4';
    }
    constructor(stream, opts = {}) {
      this.stream = stream;
      this.mimeType = opts.mimeType || 'audio/webm;codecs=opus';
      this.state = 'inactive';
      this.ondataavailable = null;
      this.onstop = null;
      this.onerror = null;
    }
    start() {
      this.state = 'recording';
    }
    stop() {
      if (this.state === 'inactive') return;
      this.state = 'inactive';
      const blob = new Blob([window.__nextVoicePayload], { type: this.mimeType });
      if (this.ondataavailable) this.ondataavailable({ data: blob });
      if (this.onstop) this.onstop();
    }
  }
  window.MediaRecorder = StubMediaRecorder;
})();
"""


FAKE_SPEECH_RECOGNITION_INIT = """
(() => {
  window.__speechLangs = [];
  window.__nextSpeechTranscript = '';

  class StubSpeechRecognition {
    constructor() {
      this.lang = 'en-US';
      this.continuous = false;
      this.interimResults = true;
      this.maxAlternatives = 1;
      this.onresult = null;
      this.onerror = null;
      this.onend = null;
    }
    start() {
      window.__speechLangs.push(this.lang);
      window.__activeStubRec = this;
    }
    stop() {
      const text = window.__nextSpeechTranscript;
      if (text && this.onresult) {
        const result = [{ transcript: text }];
        result.isFinal = true;
        this.onresult({ results: [result] });
      }
      if (this.onend) this.onend();
    }
    abort() {
      if (this.onend) this.onend();
    }
  }
  window.webkitSpeechRecognition = StubSpeechRecognition;
})();
"""


def test_server_voice_answer_grades_card_and_suppresses_mobile_autofocus(
    app,
    browser: Browser,
    base_url: str,
    default_deck: list[int],
    stt_e2e_config,
):
    stt_e2e_config["STT_PROVIDER"] = "fake"
    before = len(_log_lines(app))

    # Emulate a mobile touch phone (coarse pointer, 390x844).
    ctx = browser.new_context(
        base_url=base_url,
        viewport={"width": 390, "height": 844},
        has_touch=True,
        is_mobile=True,
    )
    ctx.add_init_script(FAKE_MEDIA_RECORDER_INIT)
    page = ctx.new_page()
    _login(page)

    page.goto("/practice/start?text=1")
    top = page.locator('.deck-card[data-top="true"]')
    box = top.get_by_test_id("text-answer-input")
    mic = top.get_by_test_id("voice-answer-btn")

    expect(mic).to_be_visible()
    # Comfortable >= 44x44px touch target on mobile, and input is NOT auto-focused
    # so the mobile keyboard stays closed until tapped.
    mic_box = mic.bounding_box()
    assert mic_box["width"] >= 44 and mic_box["height"] >= 44
    expect(box).not_to_be_focused()

    # 1. Empty transcript leaves the card on the prompt with a friendly retry notice.
    page.evaluate("window.__nextVoicePayload = 'FAKE_STT:   '")
    mic.click()
    expect(top.get_by_test_id("voice-listening")).to_be_visible()
    mic.click()
    expect(top.get_by_test_id("voice-notice")).to_contain_text("Didn't catch anything")
    assert page.evaluate("window.__tracksStopped") == 1

    # 2. Spoken right answer transcribes, shows "You said", grades as Good, and moves on.
    front = top.locator('[data-face="prompt"]').inner_text().strip()
    answer = front.replace("front", "back")
    page.evaluate(f"window.__nextVoicePayload = {json.dumps('FAKE_STT:' + answer)}")

    mic.click()
    expect(mic).to_have_attribute("aria-pressed", "true")
    mic.click()

    expect(top.get_by_test_id("judge-verdict")).to_have_attribute("data-verdict", "correct")
    expect(top.get_by_test_id("verdict-label")).to_have_text("You said")
    expect(top.get_by_test_id("typed-answer")).to_have_text(answer)
    expect(page.get_by_text("Progress: 1 / 10")).to_be_visible()
    assert page.evaluate("window.__tracksStopped") == 2

    for _ in range(50):
        lines = _log_lines(app)[before:]
        judgements = [e for e in lines if e["event"] == "judgement"]
        grades = [e for e in lines if e["event"] == "grade"]
        if grades:
            break
        page.wait_for_timeout(100)
    assert judgements[0]["input_source"] == "voice"
    assert judgements[0]["typed_answer"] == answer
    assert grades[0]["final_rating"] == "Good"

    ctx.close()


def test_browser_stt_switches_language_by_card_tag_and_reverse_direction(
    app,
    test_user_id: int,
    clean_user_data: None,  # noqa: ARG001
    authenticated_page: Page,
    stt_e2e_config,
):
    stt_e2e_config["STT_PROVIDER"] = "browser"
    stt_e2e_config["STT_LANGUAGE"] = "en-US"
    stt_e2e_config["STT_TAGS"] = {
        "spanish": {"language": "es-ES", "reverse_language": "en-US"},
    }

    with app.app_context():
        spanish = Tag(name="spanish", user_id=test_user_id)
        db.session.add(spanish)
        db.session.flush()
        for i in range(5):
            db.session.add(Card(
                front=f"English {i}",
                back=f"Español {i}",
                user_id=test_user_id,
                tags=[spanish],
            ))
        db.session.commit()

    page = authenticated_page
    page.add_init_script(FAKE_SPEECH_RECOGNITION_INIT)
    page.goto("/practice/start?text=1&direction=mixed&tags=spanish")

    # Card 0 (index 0 -> forward): prompt is English, answer is Spanish -> expects es-ES.
    top = page.locator('.deck-card[data-top="true"]')
    prompt0 = top.locator('[data-face="prompt"]').inner_text().strip()
    expected0 = prompt0.replace("English", "Español")
    page.evaluate(f"window.__nextSpeechTranscript = {json.dumps(expected0)}")

    mic = top.get_by_test_id("voice-answer-btn")
    mic.click()
    mic.click()

    expect(top.get_by_test_id("verdict-label")).to_have_text("You said")
    expect(page.get_by_text("Progress: 1 / 5")).to_be_visible()

    # Card 1 (index 1 -> reverse): prompt is Spanish, answer is English -> switches to en-US!
    top = page.locator('.deck-card[data-top="true"]')
    page.evaluate("window.__nextSpeechTranscript = 'wrong guess'")
    top.get_by_test_id("voice-answer-btn").click()
    top.get_by_test_id("voice-answer-btn").click()

    expect(top.get_by_test_id("judge-verdict")).to_have_attribute("data-verdict", "incorrect")
    expect(top.get_by_test_id("verdict-label")).to_have_text("You said")
    assert page.evaluate("window.__speechLangs") == ["es-ES", "en-US"]

    # Override wrong verdict with "I was right".
    top.get_by_role("button", name=re.compile("I was right")).click()
    expect(page.get_by_text("Progress: 2 / 5")).to_be_visible()


def test_escape_cancels_active_recording_without_leaving_session(
    app,
    browser: Browser,
    base_url: str,
    default_deck: list[int],
    stt_e2e_config,
):
    stt_e2e_config["STT_PROVIDER"] = "fake"
    ctx = browser.new_context(base_url=base_url)
    ctx.add_init_script(FAKE_MEDIA_RECORDER_INIT)
    page = ctx.new_page()
    _login(page)

    page.goto("/practice/start?text=1")
    top = page.locator('.deck-card[data-top="true"]')
    mic = top.get_by_test_id("voice-answer-btn")

    # Blur input first, start recording, then press Escape: cancels recording, stays on session.
    page.evaluate("document.activeElement && document.activeElement.blur()")
    page.evaluate("window.__nextVoicePayload = 'FAKE_STT:should not submit'")
    mic.click()
    expect(top.get_by_test_id("voice-listening")).to_be_visible()

    page.keyboard.press("Escape")
    expect(top.get_by_test_id("voice-listening")).to_be_hidden()
    expect(page).to_have_url(re.compile(r"/practice/session\?"))
    expect(top.get_by_test_id("judge-verdict")).to_have_count(0)
    assert page.evaluate("window.__tracksStopped") == 1

    ctx.close()
