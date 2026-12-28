"""Kokoro is the speech engine; if it's unavailable the Windows voice takes over."""
import asyncio
from unittest.mock import patch

import edc.audio.tts_engine as tts


def test_kokoro_then_windows_voice():
    loop = asyncio.new_event_loop()
    tts._kokoro_failed = False
    try:
        wav, sr = tts._synth_wav(loop, "Kokoro test.", "en-US-GuyNeural")
        assert wav[:4] == b"RIFF" and sr == 24000  # Kokoro's rate

        tts._kokoro_failed = True
        wav, sr = tts._synth_wav(loop, "Windows test.", "en-US-GuyNeural")
        assert wav[:4] == b"RIFF" and sr == 16000  # Windows OneCore rate
    finally:
        tts._kokoro_failed = False
        loop.close()


def test_every_voice_id_maps_to_a_kokoro_voice():
    engine = tts.TTSEngine()
    used = set(tts._ALERT_VOICE_POOL) | {tts.TTSEngine._SQUADRON_VOICE}
    engine._comms_voice_pool = []
    with patch.object(tts, "QThread"), patch.object(tts, "TTSWorker"), patch.object(tts, "CommsWorker"):
        engine.start()
    used |= set(engine._comms_voice_pool)
    assert used <= set(tts._KOKORO_VOICE) | set(tts._EXTRA_KOKORO_VOICES)   # old Edge ids, or Kokoro's own


def test_ship_computer_fx_keeps_peak_and_length():
    import numpy as np
    sr = 24000
    x = (0.5 * np.sin(2 * np.pi * 220 * np.arange(sr) / sr)).astype("float32")
    y = tts._ship_computer_fx(x, sr)
    assert len(y) == len(x) and y.dtype == np.float32
    assert abs(np.abs(y).max() - 0.5) < 1e-4
    assert not np.allclose(x, y)
    assert len(tts._ship_computer_fx(np.zeros(0, dtype="float32"), sr)) == 0


def test_every_installed_kokoro_voice_is_selectable_and_old_indexes_keep_their_voice():
    from edc.audio import tts_engine as t
    assert len(t._ALERT_VOICE_POOL) == len(t._ALERT_VOICE_DISPLAY) == 54
    assert t._ALERT_VOICE_POOL[:3] == ["en-US-AriaNeural", "en-US-JennyNeural", "en-US-GuyNeural"]   # saved index 0-2
    kokoro = {t._KOKORO_VOICE.get(v) or v for v in t._ALERT_VOICE_POOL}
    assert len(kokoro) == 54 and "ff_siwis" in kokoro
    assert "Siwis — French accent Female" in t._ALERT_VOICE_DISPLAY


def test_npc_comms_use_every_other_voice():
    """Commander Assist and squadron chat keep their own voice; NPC comms get all the
    rest, female and accented ones included (was 10 male voices)."""
    engine = tts.TTSEngine(voice_index=2)                                 # Michael (am_michael)
    pool = engine._npc_voices()
    kokoro = {tts._KOKORO_VOICE.get(v) or v for v in pool}
    assert len(pool) == len(kokoro) == 52                                 # 54 minus commander and squadron
    assert "am_michael" not in kokoro and "am_fenrir" not in kokoro
    assert {"af_heart", "bf_emma", "ff_siwis", "jm_kumo"} <= kokoro
    engine._voice_index = 0                                               # Commander voice changed to Heart
    assert "af_heart" not in {tts._KOKORO_VOICE.get(v) or v for v in engine._npc_voices()}


def test_phonon_engine_speaks_offline_and_falls_back_to_windows():
    from types import SimpleNamespace
    loop = asyncio.new_event_loop()
    engine = tts.TTSEngine()
    engine.load_from_config(SimpleNamespace(tts_engine="phonon", phonon_voice_index=0))
    tts._phonon_failed = False
    try:
        wav, sr = tts._synth_wav(loop, "Phonon test.", "Toby")
        assert wav[:4] == b"RIFF" and sr == 24000
        wav, _ = tts._synth_wav(loop, "Unknown voice uses the default.", "en-US-GuyNeural")  # never downloads
        assert wav[:4] == b"RIFF"
        tts._phonon_failed = True
        wav, sr = tts._synth_wav(loop, "Windows test.", "Toby")
        assert sr == 16000
    finally:
        tts._phonon_failed = False
        engine.load_from_config(SimpleNamespace(tts_engine="kokoro"))
        loop.close()


def test_phonon_has_its_own_voice_list_and_saved_choice():
    from types import SimpleNamespace
    engine = tts.TTSEngine(voice_index=2)
    try:
        engine.load_from_config(SimpleNamespace(tts_engine="phonon", phonon_voice_index=1, tts_voice_index=2))
        voices = dict(engine.get_available_voices())
        assert len(voices) == 43 and voices[0] == "Default — Phonon default" and voices[1] == "Zoey — US Female"
        assert engine._commander_voice() == "Zoey"
        pool = engine._npc_voices()
        assert "Zoey" not in pool and "Hugh" not in pool and "Azgorath" not in pool   # commander, squadron, character
        assert len(pool) == 29                                                      # 30 people minus commander and squadron
        assert engine._squadron_voice() == "Hugh"
        engine.load_from_config(SimpleNamespace(tts_engine="kokoro", phonon_voice_index=1, tts_voice_index=2))
        assert engine._commander_voice() == "en-US-GuyNeural"                        # Kokoro choice kept
        assert len(engine.get_available_voices()) == 54
    finally:
        engine.load_from_config(SimpleNamespace(tts_engine="kokoro"))


def test_phonon_manifest_names_match_downloaded_voice_files():
    import json
    from pathlib import Path
    m = json.loads(Path("settings/phonon_voices.json").read_text(encoding="utf-8"))
    names = [v["name"] for v in m["voices"] if v.get("voice_id")]
    assert len(names) == len(set(names)) == 42
    assert all(len(v["sha256"]) == 64 for v in m["voices"] if v.get("voice_id"))
