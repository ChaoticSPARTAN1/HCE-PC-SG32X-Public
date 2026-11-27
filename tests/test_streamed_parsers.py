import hashlib
import io
import unittest
import zlib

from installer import game_cartridge, game_stream, inputs


class StreamedParserTests(unittest.TestCase):
    def test_each_overlay_carries_the_identical_code_and_its_own_checksum(self):
        cold = bytes(range(128))
        block = game_cartridge.DATA_OFFSET - game_cartridge.DIRECTORY_OFFSET
        count = len(inputs.MAPS)
        stream = io.BytesIO(b"".join(bytes([i]) + bytes(block - 1) for i in range(count)))
        rows = [{"offset": i * block, "bytes": block} for i in range(count)]
        game_stream._bind_parser_code(stream, rows, cold, lambda: False)
        for i, row in enumerate(rows):
            stream.seek(row["offset"])
            overlay = stream.read(block)
            self.assertEqual(overlay, bytes([i]) + bytes(511) + cold + bytes(block - 512 - len(cold)))
            self.assertEqual(row["crc32"], zlib.crc32(overlay))
            self.assertEqual(row["sha256"], hashlib.sha256(overlay).hexdigest())

    def test_rejects_an_occupied_slot_and_truncated_overlay(self):
        row = {"offset": 0, "bytes": 4096}
        for data in (bytes(512) + b"x" + bytes(3583), bytes(4095)):
            with self.assertRaises(inputs.InputError):
                game_stream._bind_parser_code(io.BytesIO(data), [row], b"parser", lambda: False)
