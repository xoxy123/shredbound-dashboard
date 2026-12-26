"""Offline fixture only. No external media, accounts or network required."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

if __package__:
    from . import render_cut as cut
else:
    import render_cut as cut


class CutTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.srt = self.root / "test.srt"
        self.out = self.root / "take.mp4"

    def test_invalid_and_overlapping_cues(self):
        for srt in ["", "1\n00:00:00,000 --> 00:00:02,500\nLong",
                    "1\n00:00:00,000 --> 00:00:01,500\nA\n\n2\n00:00:01,000 --> 00:00:01,800\nB"]:
            self.srt.write_text(srt)
            with self.assertRaises(ValueError):
                list(cut.cues(self.srt, 2))

    def test_refuse_original_or_existing_pair(self):
        for target in (self.out, self.out.with_suffix('.cover.jpg')):
            target.write_bytes(b'original')
            with self.assertRaises(FileExistsError):
                cut.render(self.out, None, self.srt, 'One more run?', .4, self.out)
            self.assertEqual(target.read_bytes(), b'original')
            target.unlink()

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe') and
                         (cut.FONTS / cut.VARIABLE).exists() and (cut.FONTS / cut.MEDIUM).exists(),
                         'Needs local ffmpeg, ffprobe and TikTok Sans')
    def test_portrait_with_narration_or_premixed(self):
        game = self.root / "master's clip.mp4"
        voice = self.root / 'track.wav'
        subprocess.run(cut.FFMPEG + [
            '-f', 'lavfi', '-i', 'color=0x23587a:size=360x640:rate=60:duration=2.25',
            '-f', 'lavfi', '-i', 'anoisesrc=duration=2.25:amplitude=0.05:seed=12',
            '-c:v', 'libx264', '-c:a', 'aac', str(game)], check=True)
        subprocess.run(cut.FFMPEG + ['-f', 'lavfi', '-i',
                       'anoisesrc=duration=1.5:amplitude=0.1:seed=1', str(voice)], check=True)
        self.srt.write_text('\ufeff1\r\n00:00:00,500 --> 00:00:01,125\r\nMånga åk!\r\n\r\n'
                            '2\r\n00:00:01,500 --> 00:00:01,780\r\nÇa passe ?', encoding='utf-8')
        original = game.read_bytes()
        for track, name in [(voice, 'spoken.mp4'), (None, 'premixed.mp4')]:
            out, jpg = cut.render(game, track, self.srt, 'Ett sista|åk?', .4, self.root / name)
            media = cut.streams(out)
            self.assertEqual(media['video']['nb_frames'], '135')
            self.assertEqual(media['video']['avg_frame_rate'], '60/1')
            self.assertEqual(media['audio']['codec_name'], 'aac')
            with cut.Image.open(jpg) as cover:
                self.assertEqual(cover.size, (360, 640))
                self.assertGreater(cover.crop((0, 65, 360, 238)).getextrema()[1][1], 235)
                self.assertLess(cover.crop((0, 300, 360, 640)).getextrema()[0][1], 100)
            # Downsample once and check both text bands immediately either side of cuts.
            frames = subprocess.check_output(cut.FFMPEG + [
                '-i', str(out), '-vf', 'scale=180:320,format=rgb24', '-f', 'rawvideo', '-'])
            def has_ink(frame, y1, y2):
                start = (frame * 320 + y1) * 180 * 3
                return max(frames[start:start+(y2-y1)*180*3:3]) > 170
            self.assertTrue(has_ink(101, 35, 115))
            self.assertFalse(has_ink(102, 35, 115))
            self.assertEqual([has_ink(i, 190, 245) for i in [29, 30, 67, 68, 89, 90, 106, 107]],
                             [False, True, True, False, False, True, True, False])
        self.assertEqual(game.read_bytes(), original)


if __name__ == '__main__':
    unittest.main()
