"""Live-klok: verstuurde audio + stilteduren = ontvangen audio, bij elke blokgrootte en
ook als de live-pass achterloopt. Draait los: python tests/test_live_clock.py"""
import asyncio
import sys
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from whisperlivekit.audio_processor import AudioProcessor  # noqa: E402
from whisperlivekit.silero_vad_iterator import FixedVADIterator  # noqa: E402
from whisperlivekit.timed_objects import Silence  # noqa: E402


class LoudnessVad:
    """Vervangt Silero: hard = spraak."""
    def reset_states(self):
        pass

    def __call__(self, x, sr):
        return (x.abs().max() > 0.1).float()


def run(chunk, resume=0):
    rng = np.random.default_rng(1)
    parts = [np.full(int(rng.uniform(0.3, 3) * 16000), 0.5 * (i % 2), np.float32) for i in range(60)]
    audio = np.concatenate(parts)

    async def go():
        p = AudioProcessor.__new__(AudioProcessor)
        p.args = SimpleNamespace(vac=True, diarization=False)
        p.vac = FixedVADIterator(LoudnessVad())
        p.sample_rate, p.total_pcm_samples, p._resume_samples = 16000, resume, resume
        p.transcription_queue, p.translation_queue = asyncio.Queue(), None
        p.state = SimpleNamespace(new_tokens=[])
        p._diag_feed = defaultdict(int)
        p.current_silence = Silence(is_starting=True, start=resume / 16000)
        for i in range(0, len(audio), chunk):
            block = audio[i:i + chunk]
            await p._feed_live(block, p.total_pcm_samples)
            p.total_pcm_samples += len(block)
        if p.current_silence:
            await p._end_silence()
        # Pas nu uitlezen: de live-pass liep de hele opname achter.
        clock, starts, ends, loud = 0.0, 0, 0, 0
        while not p.transcription_queue.empty():
            item = p.transcription_queue.get_nowait()
            if isinstance(item, np.ndarray):
                clock += len(item) / 16000
                loud += int((item > 0.1).sum())
            elif item.has_ended:
                assert abs(resume / 16000 + clock - item.start) < 1e-6, "stilte begint niet op de klok"
                clock += item.duration
                ends += 1
            else:
                assert item.is_starting
                starts += 1
        return clock, starts, ends, loud

    clock, starts, ends, loud = asyncio.run(go())
    assert abs(clock - len(audio) / 16000) < 1e-6, (chunk, clock, len(audio) / 16000)
    assert ends == starts + 1 and starts > 5, (starts, ends)  # +1: de beginstilte
    # De VAD oordeelt per 512 samples: een begin vlak voor een blokgrens kan in het vorige
    # blok vallen. Meer dan een frame per spraakstuk mag er niet ontbreken.
    missing = int((audio > 0.1).sum()) - loud
    assert 0 <= missing <= 512 * ends, ("spraak kwijt", missing)


if __name__ == "__main__":
    for chunk in (1600, 4096, 8000, 16000, 40000):
        run(chunk)
        run(chunk, resume=123456)
        print("OK", chunk)
