# EDChronicle — Copyright © 2026 CMDR B0B R0GERS
# Licensed under the GNU General Public License v3.0 or later (GPL-3.0-or-later).
# See the LICENSE file in the project root for full terms.

"""
TTS Engine for EDHelper.
Speech is synthesised offline with Kokoro (neural voices, models/kokoro) directly
in-thread and played via miniaudio — no subprocess, no network. If Kokoro is
unavailable, the Windows OneCore voice (WinRT SpeechSynthesizer) is used instead.
Main alerts get a subtle "ship computer" effect; the comms channel gets radio DSP.
edge-tts was dropped on 2026-10-10: Microsoft's endpoint change broke it, and Kokoro
sounded better. Voice ids are still the old Edge names so saved settings stay valid.

IMPORTANT: pyttsx3 / SAPI5 is intentionally NOT used for audio playback anywhere in
this engine. Windows classifies SAPI5 ISpVoice COM objects as "Communications" audio
sessions, which triggers Windows' automatic audio ducking (reducing other app audio,
etc. to ~20% volume). Even calling pyttsx3.init() in the main process registers the
Python process as a Communications app for the entire session.

Kokoro and WinRT only render WAV bytes in memory (no audio device, no SAPI5); we play
them ourselves.
"""

import json
import logging
import queue
import random
import threading
from pathlib import Path

from PyQt6.QtCore import QThread, QObject, pyqtSlot

log = logging.getLogger(__name__)
# Kokoro's phonemizer logs "words count mismatch" on most short phrases -- harmless
# (64 lines in one 19 h log, 2026-10-25)
logging.getLogger("phonemizer").setLevel(logging.ERROR)

# Covers both miniaudio decode and sounddevice playback — neither is safe for
# concurrent use across threads (miniaudio releases GIL, PortAudio has a single
# global stream). Synthesis still runs outside this lock.
_AUDIO_LOCK = threading.Lock()


async def _windows_wav(text: str, speed: float) -> bytes:
    from winrt.windows.media.speechsynthesis import SpeechSynthesizer
    from winrt.windows.storage.streams import DataReader
    synth = SpeechSynthesizer()
    synth.options.speaking_rate = min(6.0, max(0.5, speed))
    stream = await synth.synthesize_text_to_stream_async(text)
    reader = DataReader(stream.get_input_stream_at(0))
    n = await reader.load_async(stream.size)
    buf = bytearray(n)
    reader.read_bytes(buf)
    return bytes(buf)


# Kokoro voice for each voice id we use (alert pool, comms pool, squadron). The ids are the
# old edge-tts names, kept so saved voice settings stay valid.
_KOKORO_VOICE = {
    "en-US-AriaNeural": "af_heart",
    "en-US-JennyNeural": "af_bella",
    "en-US-GuyNeural": "am_michael",
    "en-US-ChristopherNeural": "am_onyx",
    "en-GB-SoniaNeural": "bf_emma",
    "en-GB-RyanNeural": "bm_george",
    "en-AU-NatashaNeural": "af_sarah",
    "en-AU-WilliamNeural": "am_eric",
    "en-CA-ClaraNeural": "af_nicole",
    "en-IE-EmilyNeural": "bf_isabella",
    "en-CA-LiamNeural": "am_liam",
    "en-IE-ConnorNeural": "bm_lewis",
    "en-IN-PrabhatNeural": "bm_daniel",
    "en-US-EricNeural": "am_echo",
    "en-US-RogerNeural": "am_puck",
    "en-GB-ThomasNeural": "bm_fable",
    "en-US-SteffanNeural": "am_fenrir",
}
_KOKORO_DIR = Path(__file__).resolve().parents[2] / "models" / "kokoro"
# ponytail: one lock for load + synth — espeak phonemizer isn't thread-safe; both channels share it
_kokoro_lock = threading.Lock()
_kokoro = None          # kokoro_onnx.Kokoro, preloaded in the background by TTSEngine.start()
_kokoro_failed = False  # model/package missing or broken: go straight to the Windows voice


def _load_kokoro():
    """Load the model once (~1.5s idle, ~6s while the game loads). Caller holds _kokoro_lock."""
    global _kokoro
    if _kokoro is None:
        from kokoro_onnx import Kokoro
        _kokoro = Kokoro(str(_KOKORO_DIR / "kokoro-v1.0.int8.onnx"),
                         str(_KOKORO_DIR / "voices-v1.0.bin"))
        log.info("Kokoro TTS loaded from %s", _KOKORO_DIR)


def _preload_kokoro():
    global _kokoro_failed
    with _kokoro_lock:
        try:
            _load_kokoro()
        except Exception as e:
            _kokoro_failed = True
            log.warning("Kokoro TTS unavailable (%s) — using Windows voice", e)


def _kokoro_wav(text: str, voice: str, speed: float) -> tuple[bytes, int] | None:
    """Offline neural voice. Returns None if Kokoro isn't available."""
    global _kokoro_failed
    import io
    import wave
    import numpy as np
    with _kokoro_lock:
        if _kokoro_failed:
            return None
        try:
            _load_kokoro()
            kvoice = _KOKORO_VOICE.get(voice) or (voice if voice in _EXTRA_KOKORO_VOICES else "am_michael")
            samples, sr = _kokoro.create(text, voice=kvoice, speed=min(2.0, max(0.5, speed)),
                                         lang="en-gb" if kvoice.startswith("b") else "en-us")
        except Exception as e:
            _kokoro_failed = True
            log.warning("Kokoro TTS unavailable (%s) — using Windows voice", e)
            return None
    return _wav(samples, sr)


def _wav(samples, sr: int) -> tuple[bytes, int]:
    import io
    import wave
    import numpy as np
    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("int16").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm)
    return buf.getvalue(), sr


# Phonon (models/phonon, installed by download_models.py): the second neural engine, picked in
# settings (Evan 2026-12-28). Its voices are listed in settings/phonon_voices.json.
_PHONON_DIR = Path(__file__).resolve().parents[2] / "models" / "phonon"
_PHONON_VOICES = json.loads((Path(__file__).resolve().parents[2] / "settings" / "phonon_voices.json")
                            .read_text(encoding="utf-8"))["voices"]
_phonon_lock = threading.Lock()
_phonon: dict = {}       # duration_delta -> ptts.TTS; speed is fixed when a model loads (~0.4 s)
_phonon_failed = False
_engine = "kokoro"       # "kokoro" or "phonon", set by TTSEngine.load_from_config


def _phonon_delta(speed: float) -> float:
    # 0 at the default rate: Evan preferred Phonon's own pace to a -0.3 speed-up (2026-12-28)
    return round(min(0.5, max(-0.5, 1.0 - speed)), 2)


def _phonon_wav(text: str, voice: str, speed: float) -> tuple[bytes, int] | None:
    """Offline neural voice (Phonon). Returns None if Phonon isn't available."""
    global _phonon_failed
    with _phonon_lock:
        if _phonon_failed:
            return None
        try:
            delta = _phonon_delta(speed)
            if delta not in _phonon:
                import ptts
                ptts.set_num_threads(4)
                _phonon[delta] = ptts.TTS(str(_PHONON_DIR), lang="en", conditions={"duration_delta": delta})
                log.info("Phonon TTS loaded from %s (duration_delta %s)", _PHONON_DIR, delta)
            tts = _phonon[delta]
            # Only local voices: an unknown name would make ptts download it from its catalogue
            name = "default" if voice == "Default" else voice
            samples = tts.synth(text, voice=name if name in tts.voices else "default")
            sr = tts.sample_rate
        except Exception as e:
            _phonon_failed = True
            log.warning("Phonon TTS unavailable (%s) — using Windows voice", e)
            return None
    return _wav(samples, sr)


def _ship_computer_fx(data, sr: int):
    """Commander channel only: subtle 'ship computer' timbre — a 6 ms metallic comb
    plus 20% ring modulation at 45 Hz. Peak-matched so the volume setting is unchanged."""
    import numpy as np
    from scipy.signal import lfilter
    if not len(data):
        return data
    delay = int(sr * 0.006)
    a = np.zeros(delay + 1, dtype="float32")
    a[0], a[delay] = 1.0, -0.35
    out = lfilter([1.0], a, data).astype("float32")
    t = np.arange(len(out), dtype="float32") / sr
    out = 0.8 * out + 0.2 * out * np.sin(2 * np.pi * 45 * t, dtype="float32")
    peak_in, peak_out = float(np.abs(data).max()), float(np.abs(out).max())
    return out * (peak_in / peak_out) if peak_out > 0 else out


def _synth_wav(loop, text: str, voice: str, speed: float = 1.0) -> tuple[bytes, int]:
    """Return (wav_bytes, sample_rate): the chosen neural engine, else the Windows voice."""
    import io
    import wave
    result = (_phonon_wav if _engine == "phonon" else _kokoro_wav)(text, voice, speed)
    if result:
        return result
    wav_bytes = loop.run_until_complete(_windows_wav(text, speed))
    with wave.open(io.BytesIO(wav_bytes)) as wf:
        return wav_bytes, wf.getframerate()


_ALERT_VOICE_POOL = [
    "en-US-AriaNeural",
    "en-US-JennyNeural",
    "en-US-GuyNeural",
    "en-US-ChristopherNeural",
    "en-GB-SoniaNeural",
    "en-GB-RyanNeural",
    "en-AU-NatashaNeural",
    "en-AU-WilliamNeural",
    "en-CA-ClaraNeural",
    "en-IE-EmilyNeural",
]

_ALERT_VOICE_DISPLAY = [
    "Heart — US Female",
    "Bella — US Female",
    "Michael — US Male",
    "Onyx — US Male",
    "Emma — GB Female",
    "George — GB Male",
    "Sarah — US Female",
    "Eric — US Male",
    "Nicole — US Female",
    "Isabella — GB Female",
]

# The rest of the installed Kokoro pack (models/kokoro/voices-v1.0.bin, 54 voices),
# by their own ids, added after the old ones so saved voice indexes keep their
# voice. The non-English ones read English text with their language's accent
# (added 2026-10-23 to try out). Prefix: language/accent, then f/m.
_EXTRA_KOKORO_VOICES = [
    "af_alloy", "af_aoede", "af_jessica", "af_kore", "af_nova", "af_river", "af_sky",
    "am_adam", "am_santa", "bf_alice", "bf_lily",
    "am_echo", "am_fenrir", "am_liam", "am_puck", "bm_daniel", "bm_fable", "bm_lewis",
    "ef_dora", "em_alex", "em_santa", "ff_siwis", "hf_alpha", "hf_beta", "hm_omega", "hm_psi",
    "if_sara", "im_nicola", "jf_alpha", "jf_gongitsune", "jf_nezumi", "jf_tebukuro", "jm_kumo",
    "pf_dora", "pm_alex", "pm_santa", "zf_xiaobei", "zf_xiaoni", "zf_xiaoxiao", "zf_xiaoyi",
    "zm_yunjian", "zm_yunxi", "zm_yunxia", "zm_yunyang",
]
_ACCENT = {"a": "US", "b": "GB", "e": "Spanish accent", "f": "French accent", "h": "Hindi accent",
           "i": "Italian accent", "j": "Japanese accent", "p": "Portuguese accent", "z": "Chinese accent"}
_ALERT_VOICE_POOL += _EXTRA_KOKORO_VOICES
_ALERT_VOICE_DISPLAY += [f"{v[3:].capitalize()} — {_ACCENT[v[0]]} {'Female' if v[1] == 'f' else 'Male'}"
                         for v in _EXTRA_KOKORO_VOICES]

_PHONON_POOL = [v["name"] for v in _PHONON_VOICES]
_PHONON_DISPLAY = [
    f"{v['name']} — " + ("Character" if v.get("character") else "Phonon default" if v["name"] == "Default"
                         else f"{'GB' if v['locale'] == 'en-gb' else 'US'} {v['gender'].capitalize()}")
    for v in _PHONON_VOICES]


class TTSWorker(QObject):
    """
    Runs inside a QThread.
    Synthesises speech via _synth_wav directly in-thread (no subprocess) and
    plays through sounddevice.  Eliminates per-utterance Python startup cost.
    """

    def __init__(self, q: queue.PriorityQueue, rate: int, volume: float,
                 voice_index: int, voice_name: str):
        super().__init__()
        self._queue        = q
        self._rate         = rate
        self._volume       = volume
        self._voice_index  = voice_index
        self._voice_name   = voice_name
        self._running          = True
        self._interrupt        = threading.Event()
        self._loop             = None  # created once in run()
        self._output_device_name: str | None = None

    def set_output_device(self, device_name: str | None):
        self._output_device_name = device_name

    def interrupt(self):
        """Stop the currently playing phrase so a higher-priority one can play."""
        self._interrupt.set()

    def _speak(self, text: str, voice: str | None = None, vol_scale: float = 1.0):
        import io
        import numpy as np
        from scipy.io import wavfile

        voice = voice or self._voice_name

        if self._interrupt.is_set():
            return

        try:
            log.info("TTS _speak: synthesising %r", text[:50])
            wav_bytes, sr = _synth_wav(self._loop, text, voice, self._rate / 175)
            log.info("TTS _speak: synth done — %d bytes", len(wav_bytes))
            if not wav_bytes or self._interrupt.is_set():
                log.info("TTS _speak: skipped (empty or interrupted)")
                return
            buf = io.BytesIO(wav_bytes)
            _, data = wavfile.read(buf)
            if data.dtype == "int16":
                data = data.astype("float32") / 32768.0
            elif data.dtype == "int32":
                data = data.astype("float32") / 2147483648.0
            else:
                data = data.astype("float32")
            if data.ndim > 1:
                data = data[:, 0]
            if _engine != "phonon":   # Evan 2026-12-28: the effect makes Phonon voices vibrate
                data = _ship_computer_fx(data, sr)
            pcm = (np.clip(data * float(self._volume) * float(vol_scale), -1.0, 1.0) * 32767).astype("int16").tobytes()

            from edc.audio.play_proc import play
            log.info("TTS _speak: device started sr=%d pcm=%d bytes", sr, len(pcm))
            if play(pcm, "SIGNED16", 1, sr, self._output_device_name, self._interrupt):
                log.info("TTS _speak: device stopped")
        except Exception as e:
            log.error("TTS alert speak error: %s", e, exc_info=True)

    def _speak_one(self, text: str, voice: str | None = None, vol_scale: float = 1.0):
        self._speak(text, voice, vol_scale)

    @pyqtSlot()
    def run(self):
        import asyncio
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        log.info(
            f"TTS worker started — rate={self._rate} "
            f"volume={self._volume} voice={self._voice_name}"
        )
        try:
            while self._running:
                try:
                    item = self._queue.get(timeout=0.5)
                    text = item[2]
                    vol_scale = item[3] if len(item) > 3 else 1.0
                    if text is None:
                        break
                    self._interrupt.clear()
                    try:
                        self._speak_one(text, vol_scale=vol_scale)
                        log.debug(f"TTS spoke: {text[:60]}")
                    except Exception as e:
                        log.error(f"TTS speak error: {e}")
                except queue.Empty:
                    continue
                except Exception as e:
                    log.debug(f"TTS worker loop error: {e}")
        except SystemExit as e:
            log.critical("TTS worker SystemExit (asyncio/IOCP error) — suppressing to keep app alive: %r", e, exc_info=True)
        except BaseException as e:
            log.critical("TTS worker fatal BaseException: %r", e, exc_info=True)
            raise
        finally:
            self._loop.close()
            self._loop = None

        log.debug("TTS worker stopped")

    def stop(self):
        self._running = False


class CommsWorker(QObject):
    """
    Comms channel TTS worker. Queue items are (priority, counter, text, voice_id)
    so each utterance can use a different voice for variety.
    """

    def __init__(self, q: queue.PriorityQueue, rate: int, volume: float):
        super().__init__()
        self._queue     = q
        self._rate      = rate
        self._volume    = volume
        self._running   = True
        self._loop      = None  # created once in run()
        self._interrupt = threading.Event()
        self._output_device_name: str | None = None

    def set_output_device(self, device_name: str | None):
        self._output_device_name = device_name

    def _speak_one(self, text: str, voice_id: str | None):
        import random as _random
        from edc.audio._comms_edge_proc import _dsp_and_play

        pan = _random.uniform(-0.7, 0.7)
        voice = voice_id or "en-US-GuyNeural"

        # Cleared before synthesis, not after -- synthesis
        # takes long enough for interrupt() to fire mid-synthesis (e.g.
        # a StartJump cutting the departed system's chatter), and clearing
        # the flag afterward wiped that pending interrupt right before
        # playback, letting the old system's phrase play through anyway
        # (confirmed live: last system's system-wide announcement still
        # heard after jumping). Checking is_set() post-synthesis instead
        # of blindly clearing means an interrupt requested during
        # synthesis correctly skips playback.
        self._interrupt.clear()
        wav_bytes, sr = _synth_wav(self._loop, text, voice)
        if wav_bytes and not self._interrupt.is_set():
            _dsp_and_play(wav_bytes, sr, self._volume, pan, self._interrupt, self._output_device_name)

    @pyqtSlot()
    def run(self):
        import asyncio
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        log.info(f"TTS comms worker started — rate={self._rate} volume={self._volume}")
        try:
            while self._running:
                try:
                    _, _counter, text, voice_id = self._queue.get(timeout=0.5)
                    if text is None:
                        break
                    try:
                        self._speak_one(text, voice_id)
                    except Exception as e:
                        log.error(f"TTS comms speak error: {e}")
                except queue.Empty:
                    continue
                except Exception as e:
                    log.debug(f"TTS comms worker loop error: {e}")
        except SystemExit as e:
            log.critical("TTS comms worker SystemExit (asyncio/IOCP error) — suppressing to keep app alive: %r", e, exc_info=True)
        except BaseException as e:
            log.critical("TTS comms worker fatal BaseException: %r", e, exc_info=True)
            raise
        finally:
            self._loop.close()
            self._loop = None
        log.debug("TTS comms worker stopped")

    def interrupt(self):
        """Stop currently playing comms audio and drain the comms queue."""
        self._interrupt.set()
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break

    def stop(self):
        self._running = False


class TTSEngine:
    """
    Public API for TTS. Creates a QThread + TTSWorker.
    Call speak(text, priority) from any thread.
    priority: 1=critical, 5=normal, 9=background
    """

    def __init__(self, rate: int = 175, volume: float = 0.9, voice_index: int = 0,
                 comms_rate: int = 210, comms_volume: float = 0.35, comms_voice_index: int = 1):
        self._enabled = False
        self._rate    = rate
        self._volume        = volume
        self._voice_index   = voice_index
        self._queue         = queue.PriorityQueue()
        self._counter       = 0
        self._worker        = None
        self._thread        = None
        self._comms_enabled      = False
        self._comms_rate         = comms_rate
        self._comms_volume       = comms_volume
        self._comms_voice_index  = comms_voice_index
        self._comms_queue        = queue.PriorityQueue()
        self._comms_counter      = 0
        self._comms_worker       = None
        self._comms_thread       = None
        self._comms_voice_pool: list[str] = []
        self._last_comms_voice: str | None = None
        self._output_device_name: str | None = None
        self._phonon_voice_index = 0

    def _pool(self) -> list:
        return _PHONON_POOL if _engine == "phonon" else _ALERT_VOICE_POOL

    def _commander_voice(self, index: int | None = None) -> str:
        pool = self._pool()
        i = (self._phonon_voice_index if _engine == "phonon" else self._voice_index) if index is None else index
        return pool[i] if 0 <= i < len(pool) else pool[0]

    def set_output_device(self, device_name: str | None):
        """Set the audio output device by name (None = OS default). Applies immediately."""
        self._output_device_name = device_name
        if self._worker:
            self._worker.set_output_device(device_name)
        if self._comms_worker:
            self._comms_worker.set_output_device(device_name)

    def start(self):
        """Start the TTS worker thread."""
        if self._thread and self._thread.isRunning():
            return
        if _engine == "kokoro":
            threading.Thread(target=_preload_kokoro, name="kokoro-preload", daemon=True).start()
        from edc.audio.play_proc import warm
        warm()
        voice_name = self._commander_voice()
        self._worker = TTSWorker(
            self._queue, self._rate, self._volume,
            self._voice_index, voice_name
        )
        self._worker.set_output_device(self._output_device_name)
        self._thread = QThread()
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._thread.start()
        log.info(f"TTS engine thread started — voice={voice_name}")

        self._comms_voice_pool = self._npc_voices()
        log.info(f"TTS comms voice pool: {len(self._comms_voice_pool)} voices")

        self._comms_worker = CommsWorker(
            self._comms_queue, self._comms_rate, self._comms_volume
        )
        self._comms_worker.set_output_device(self._output_device_name)
        self._comms_thread = QThread()
        self._comms_worker.moveToThread(self._comms_thread)
        self._comms_thread.started.connect(self._comms_worker.run)
        self._comms_thread.start()
        log.info("TTS comms thread started")

    def stop(self):
        """Stop the worker thread cleanly."""
        if self._worker:
            self._worker.stop()
        try:
            self._queue.put_nowait((0, 0, None, 1.0))
        except Exception:
            pass
        if self._thread:
            self._thread.quit()
            self._thread.wait(3000)

        if self._comms_worker:
            self._comms_worker.stop()
        try:
            self._comms_queue.put_nowait((0, 0, None, None))
        except Exception:
            pass
        if self._comms_thread:
            self._comms_thread.quit()
            self._comms_thread.wait(3000)

    def set_enabled(self, enabled: bool):
        self._enabled = bool(enabled)

    _COMBAT_PRIORITY = 2

    def _drain_non_combat(self):
        """Remove queued phrases below combat priority so combat speaks next."""
        survivors = []
        while True:
            try:
                item = self._queue.get_nowait()
                if item[0] <= self._COMBAT_PRIORITY or item[2] is None:
                    survivors.append(item)
            except queue.Empty:
                break
        for item in survivors:
            self._queue.put_nowait(item)

    def drain(self):
        """Drain all queued main-channel phrases without interrupting current speech."""
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break

    def drain_comms(self):
        """Drain all queued comms-channel phrases without interrupting current speech.
        Mirrors drain() but for _comms_queue — system-wide NPC chatter that hasn't
        started playing yet, e.g. still queued when the player jumps out."""
        while True:
            try:
                self._comms_queue.get_nowait()
            except queue.Empty:
                break

    def clear(self):
        """Drain all queued phrases and interrupt current speech — hard context wipe."""
        self.drain()
        if self._worker:
            self._worker.interrupt()

    def interrupt_comms(self):
        """Interrupt comms channel only — leaves main alert channel untouched."""
        if self._comms_worker:
            self._comms_worker.interrupt()

    def stop_comms(self):
        """Drain queued comms phrases AND interrupt whatever's currently
        playing — used when the player leaves the system those messages
        belonged to (StartJump), since a system-wide NPC broadcast from the
        system you're departing has no business continuing mid-jump. The
        main Commander Assist channel is deliberately untouched here."""
        self.drain_comms()
        self.interrupt_comms()

    def speak(self, text: str, priority: int = 5, volume_scale: float = 1.0):
        """Queue a phrase. Lower priority number = spoken sooner.
        volume_scale multiplies the configured TTS volume for this phrase only
        (e.g. 0.5 = half volume for softer notifications)."""
        if not self._enabled:
            return
        if not isinstance(text, str) or not text.strip():
            return
        if priority <= self._COMBAT_PRIORITY:
            self._drain_non_combat()
            self.interrupt_comms()
        self._counter += 1
        try:
            self._queue.put_nowait((priority, self._counter, text, volume_scale))
        except Exception:
            pass

    def speak_comms(self, text: str):
        """Queue a comms phrase using a randomly picked voice from the pool,
        excluding whichever voice spoke last -- plain random.choice() could
        otherwise pick the same voice several times in a row by chance,
        which is what made a 10-voice pool feel like only 2-3 voices in
        practice (confirmed: comms message volume per session is low
        enough that pure randomness clusters easily)."""
        if not self._comms_enabled:
            return
        if not isinstance(text, str) or not text.strip():
            return
        if self._comms_queue.qsize() >= 3:
            return
        pool = getattr(self, "_comms_voice_pool", [])
        if not pool:
            voice_id = None
        elif len(pool) == 1:
            voice_id = pool[0]
        else:
            choices = [v for v in pool if v != self._last_comms_voice]
            voice_id = random.choice(choices)
        self._last_comms_voice = voice_id
        self._comms_counter += 1
        try:
            self._comms_queue.put_nowait((5, self._comms_counter, text, voice_id))
        except Exception:
            pass

    # Fixed (not randomized) voice — squadron chat is real people, not
    # simulated NPC background chatter, so it should sound like the same
    # "operator" every time rather than a different random voice per line.
    _SQUADRON_VOICE = "en-US-SteffanNeural"
    _PHONON_SQUADRON_VOICE = "Hugh"

    def _squadron_voice(self) -> str:
        return self._PHONON_SQUADRON_VOICE if _engine == "phonon" else self._SQUADRON_VOICE

    def speak_squadron(self, text: str):
        """Queue a squadron-chat phrase using a fixed voice distinct from
        both the main alert voice and the randomized NPC comms pool."""
        if not self._comms_enabled:
            return
        if not isinstance(text, str) or not text.strip():
            return
        if self._comms_queue.qsize() >= 3:
            return
        self._comms_counter += 1
        try:
            self._comms_queue.put_nowait((5, self._comms_counter, text, self._squadron_voice()))
        except Exception:
            pass

    def _npc_voices(self) -> list:
        """NPC comms: every installed voice -- female and accented ones too --
        except the Commander Assist voice and the squadron voice, which stay
        fixed and easy to tell apart (each Kokoro voice once). Phonon: its character voices
        (demons, dragons, ...) are left out of NPC chatter."""
        if _engine == "phonon":
            taken = {self._commander_voice(), self._PHONON_SQUADRON_VOICE}
            return [v["name"] for v in _PHONON_VOICES if v["name"] not in taken and not v.get("character")]
        kokoro = lambda v: _KOKORO_VOICE.get(v) or v
        taken = {kokoro(self._commander_voice()), kokoro(self._SQUADRON_VOICE)}
        out = []
        for v in _ALERT_VOICE_POOL:
            if kokoro(v) not in taken:
                taken.add(kokoro(v))
                out.append(v)
        return out

    def load_from_config(self, cfg):
        """Apply settings from AppConfig."""
        global _engine
        try:
            _engine = "phonon" if getattr(cfg, "tts_engine", "kokoro") == "phonon" else "kokoro"
            self._phonon_voice_index = int(getattr(cfg, "phonon_voice_index", 0) or 0)
            self._enabled = bool(getattr(cfg, "tts_enabled", False))
            self._rate    = int(getattr(cfg, "tts_rate", 175) or 175)
            self._volume        = float(getattr(cfg, "tts_volume", 0.9) or 0.9)
            self._voice_index   = int(getattr(cfg, "tts_voice_index", 0) or 0)
            self._comms_enabled = bool(getattr(cfg, "comms_enabled", False))
            self._comms_rate        = int(getattr(cfg, "comms_rate", 210) or 210)
            self._comms_volume      = float(getattr(cfg, "comms_volume", 0.35) or 0.35)
            self._comms_voice_index = int(getattr(cfg, "comms_voice_index", 1) or 1)
            if self._worker:
                self._worker._rate       = self._rate
                self._worker._volume     = self._volume
                self._worker._voice_name = self._commander_voice()
            if self._comms_worker:
                self._comms_worker._rate   = self._comms_rate
                self._comms_worker._volume = self._comms_volume
                self._comms_voice_pool = self._npc_voices()   # the Commander voice may have changed
        except Exception:
            pass

    def speak_test(self, text: str, voice_index: int):
        """Speak a test phrase using the exact selected voice. Runs in a daemon thread."""
        import asyncio
        import threading
        voice_name = self._commander_voice(voice_index)
        worker = TTSWorker(queue.PriorityQueue(), self._rate, self._volume, voice_index, voice_name)

        def _run_test():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            worker._loop = loop
            try:
                worker._speak(text, voice_name)
            finally:
                loop.close()
                worker._loop = None

        threading.Thread(target=_run_test, daemon=True).start()

    def get_available_voices(self) -> list:
        """Returns list of (index, display_name) for settings dialog — the chosen engine's voices."""
        return list(enumerate(_PHONON_DISPLAY if _engine == "phonon" else _ALERT_VOICE_DISPLAY))

