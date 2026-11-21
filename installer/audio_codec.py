"""Bounded source-rate PCM16 and Xbox ADPCM decoding for offline conversion."""
import struct

from . import inputs

MAX_ENCODED = 4 << 20
STEPS = (7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31,
         34, 37, 41, 45, 50, 55, 60, 66, 73, 80, 88, 97, 107, 118, 130, 143,
         157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544,
         598, 658, 724, 796, 876, 963, 1060, 1166, 1282, 1411, 1552, 1707,
         1878, 2066, 2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428, 4871,
         5358, 5894, 6484, 7132, 7845, 8630, 9493, 10442, 11487, 12635,
         13899, 15289, 16818, 18500, 20350, 22385, 24623, 27086, 29794, 32767)
INDEX_DELTA = (-1, -1, -1, -1, 2, 4, 6, 8)


class AudioUnsupported(inputs.InputError):
    """The original audio is retained but its decoder is not qualified."""


def decode_pcm16(data, encoding, channels, cancelled=lambda: False):
    """Return interleaved signed little-endian PCM16 without gain or resampling."""
    if (not isinstance(data, bytes) or len(data) > MAX_ENCODED or
            type(channels) is not int or channels not in (1, 2)):
        raise inputs.InputError("Source audio type, size or channel count is invalid")
    inputs._check_cancel(cancelled)
    if type(encoding) is not int:
        raise inputs.InputError("Source audio encoding must be an integer")
    if encoding == 0:
        if len(data) % (2 * channels):
            raise inputs.InputError("PCM16 data ends within a source frame")
        output = bytearray(len(data))
        for start in range(0, len(data), 65536):
            inputs._check_cancel(cancelled)
            chunk = data[start:start + 65536]
            output[start:start + len(chunk):2] = chunk[1::2]
            output[start + 1:start + len(chunk):2] = chunk[::2]
        return bytes(output)
    if encoding != 1:
        raise AudioUnsupported("A verified IMA ADPCM or Vorbis decoder is required")
    block_bytes = 36 * channels
    if len(data) % block_bytes:
        raise inputs.InputError("Xbox ADPCM data ends within a channel block")
    output = bytearray(len(data) // block_bytes * 64 * channels * 2)
    destination = 0
    for block in range(0, len(data), block_bytes):
        inputs._check_cancel(cancelled)
        for channel in range(channels):
            predictor, index, _ = struct.unpack_from("<hBB", data, block + channel * 4)
            if index > 88:
                raise inputs.InputError("Xbox ADPCM step index is outside its source range")
            struct.pack_into("<h", output, destination + channel * 2, predictor)
            # Each source block includes the predictor and 63 coded frames.
            for frame in range(1, 64):
                code_index = frame - 1
                offset = block + channels * 4 + (code_index // 8) * channels * 4 + channel * 4
                code = (data[offset + (code_index % 8) // 2] >> (4 * (code_index & 1))) & 15
                step = STEPS[index]
                delta = ((step >> 3) + (step if code & 4 else 0) +
                         (step >> 1 if code & 2 else 0) + (step >> 2 if code & 1 else 0))
                predictor = max(-32768, min(32767, predictor + (-delta if code & 8 else delta)))
                index = max(0, min(88, index + INDEX_DELTA[code & 7]))
                struct.pack_into("<h", output, destination + (frame * channels + channel) * 2, predictor)
        destination += 64 * channels * 2
    return bytes(output)
