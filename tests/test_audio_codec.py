"""Audio bounds, channel order, nibble order, saturation and cancellation."""
import struct
import unittest

from installer import audio_codec, inputs


class AudioCodecTests(unittest.TestCase):
    def test_pcm_endian_and_channels(self):
        raw = struct.pack('>4h', -32768, 32767, -1, 123)
        self.assertEqual(audio_codec.decode_pcm16(raw, 0, 2), struct.pack('<4h', -32768, 32767, -1, 123))
        with self.assertRaises(inputs.InputError):audio_codec.decode_pcm16(raw[:-2], 0, 2)

    def test_predictor_and_low_nibble(self):
        raw = struct.pack('<hBB', 100, 0, 0) + bytes((0x91,)) + bytes(31)
        pcm = struct.unpack('<64h', audio_codec.decode_pcm16(raw, 1, 1))
        self.assertEqual(pcm[:3], (100, 101, 100))
        changed = raw[:-1] + bytes((raw[-1] ^ 0xf0,))
        self.assertEqual(audio_codec.decode_pcm16(raw, 1, 1), audio_codec.decode_pcm16(changed, 1, 1))

    def test_stereo_chunks_and_block_reset(self):
        raw = struct.pack('<hBBhBB', 32000, 88, 0, -32000, 88, 0) + (bytes((0x77,)) * 4 + bytes((0xff,)) * 4) * 8
        decoded = audio_codec.decode_pcm16(raw * 2, 1, 2)
        values = struct.unpack('<256h', decoded)
        self.assertEqual(values[:4], (32000, -32000, 32767, -32768))
        self.assertEqual(decoded[:256], decoded[256:])

    def test_invalid_and_unsupported(self):
        for raw, fmt, channels in [(bytes(36), 1, 0), (bytes(36), 1, True), (bytes(36), 1, 2),
                                    (bytes((0, 0, 89, 0)) + bytes(32), 1, 1), (b'', True, 1)]:
            with self.assertRaises(inputs.InputError):audio_codec.decode_pcm16(raw, fmt, channels)
        with self.assertRaises(audio_codec.AudioUnsupported):audio_codec.decode_pcm16(b'', 3, 1)
        with self.assertRaises(inputs.InputCancelled):audio_codec.decode_pcm16(bytes(36), 1, 1, lambda: True)


if __name__ == '__main__':unittest.main()
