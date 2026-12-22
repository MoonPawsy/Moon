import audioop

from .wake import SAMPLE_RATE


class PlaybackReference:
    """Subtract the part of the microphone signal correlated with Moon's playback."""

    def __init__(self):
        self._output = None

    def prepare(self, pcm: bytes, rate: int):
        import numpy as np

        if rate != SAMPLE_RATE:
            pcm, _ = audioop.ratecv(pcm, 2, 1, rate, SAMPLE_RATE, None)
        return np.frombuffer(pcm, dtype="<i2").astype(np.float32)

    def start(self, samples, time_at_speakers: float):
        self._output = (samples, time_at_speakers)

    def clear(self):
        self._output = None

    @property
    def active(self):
        return self._output is not None

    def suppress(self, pcm: bytes, time_at_microphone: float) -> bytes:
        output = self._output
        if output is None or not pcm:
            return pcm

        import numpy as np

        samples, started_at = output
        voice = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
        expected = round((time_at_microphone - started_at) * SAMPLE_RATE)
        # Look behind the ADC time for device and room delay, allowing clock jitter.
        begin = expected - round(0.38 * SAMPLE_RATE)
        end = expected + voice.size + round(0.025 * SAMPLE_RATE)
        if end <= 0 or begin >= samples.size:
            return pcm
        reference = np.zeros(end - begin, dtype=np.float32)
        first, last = max(begin, 0), min(end, samples.size)
        reference[first - begin:last - begin] = samples[first:last]
        cumulative = np.concatenate(([0.0], np.cumsum(reference * reference, dtype=np.float64)))
        sums = np.concatenate(([0.0], np.cumsum(reference, dtype=np.float64)))
        window_sum = sums[voice.size:] - sums[:-voice.size]
        window_mean = window_sum / voice.size
        energy = cumulative[voice.size:] - cumulative[:-voice.size] - window_sum * window_mean
        if energy.max() < voice.size * 100**2:
            return pcm

        residual = voice - voice.mean()
        subtracted = False
        # Cancel up to two delayed copies, e.g. the speaker and a nearby reflection.
        for _ in range(2):
            power = float(np.dot(residual, residual))
            if not power:
                break
            matches = np.correlate(reference, residual, mode="valid")
            scores = np.abs(matches) / np.sqrt(np.maximum(energy * power, 1))
            index = int(scores.argmax())
            if scores[index] < 0.48:
                break
            gain = np.clip(matches[index] / max(energy[index], 1), -4, 4)
            residual -= gain * (reference[index:index + voice.size] - window_mean[index])
            subtracted = True
        return residual.clip(-32768, 32767).astype("<i2").tobytes() if subtracted else pcm
