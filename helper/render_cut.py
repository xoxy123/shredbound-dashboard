"""Local portrait cut and clean-frame cover. Requires Pillow, ffmpeg and ffprobe.

Use a clean gameplay export and one timed narration take per language. Omit
--voice only when the master already contains the intended spoken mix.
"""
import argparse
import io
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unicodedata

from PIL import Image, ImageDraw, ImageFont

FONTS = Path.home() / 'Movies/Shredbound/Five Hits - Project/fonts'
MEDIUM = 'TikTokSans36pt-Medium.ttf'
VARIABLE = 'TikTokSans[opsz,slnt,wdth,wght].ttf'
FFMPEG = ['ffmpeg', '-nostdin', '-hide_banner', '-loglevel', 'error', '-n']


def streams(path):
    if not path.is_file():
        raise ValueError(f'Missing local media: {path}')
    command = ['ffprobe', '-v', 'error', '-protocol_whitelist', 'file',
               '-show_streams', '-show_format', '-of', 'json', str(path)]
    info = json.loads(subprocess.check_output(command))
    result = {}
    for stream in info['streams']:
        if stream.get('disposition', {}).get('attached_pic'):
            continue
        stream.setdefault('duration', info['format'].get('duration'))
        result.setdefault(stream['codec_type'], stream)
    return result


def cues(path, duration):
    def stamp(value):
        if not re.fullmatch(r'\d{2,}:[0-5]\d:[0-5]\d[,.]\d{3}', value):
            raise ValueError(f'Invalid SRT timestamp: {value}')
        h, m, s, ms = map(int, re.split('[:,.]', value))
        return ((h * 60 + m) * 60 + s) * 1000 + ms

    last = 0
    content = path.read_text(encoding='utf-8-sig').strip()
    for index, block in enumerate(re.split(r'\n[ \t]*\n+', content), 1):
        lines = block.splitlines()
        if lines and lines[0].strip().isdigit():
            lines.pop(0)
        if len(lines) < 2 or lines[0].count('-->') != 1 or '-->' in ' '.join(lines[1:]):
            raise ValueError(f'Invalid SRT cue {index}. Use blank lines between cues.')
        start, end = [stamp(t.strip()) for t in lines[0].split('-->')]
        if start < last or end <= start or end > round(duration * 1000):
            raise ValueError(f'SRT cue {index} overlaps or falls outside the video.')
        yield start, end, ' '.join(lines[1:])
        last = end


def lettering(text, width, fonts, cover=False):
    """Measured caption style and condensed hook, both at 4x reference scale."""
    text = unicodedata.normalize('NFC', text).strip()
    if not text or len(text) > 180:
        raise ValueError('Provide short, nonempty captions and a short hook.')
    face = fonts / (VARIABLE if cover else MEDIUM)
    if not face.is_file():
        raise ValueError(f'Missing official TikTok Sans font: {face}')

    def font(size):
        f = ImageFont.truetype(str(face), size)
        if cover:
            f.set_variation_by_axes([36, 80, 900, 0])
        return f

    if cover:
        text = text.upper()
    main = font(440 if cover else 300)
    last = font(506) if cover else main
    missing = bytes(main.getmask('\U0010ffff'))
    if any(bytes(main.getmask(ch)) == missing for ch in set(text) if not ch.isspace()):
        raise ValueError(f'TikTok Sans lacks a glyph in “{text}”. Supply supported text.')
    words = text.split()
    explicit = [line.strip() for line in text.replace('|', '\n').splitlines() if line.strip()]
    if cover and len(explicit) > 1:
        lines = explicit
    elif len(words) == 1 or (not cover and main.getlength(text) <= 3300):
        lines = [text]
    else:
        pairs = [(' '.join(words[:i]), ' '.join(words[i:])) for i in range(1, len(words))]
        lines = min(pairs, key=lambda pair: max(main.getlength(pair[0]), last.getlength(pair[1])))
    if len(lines) > 3:
        raise ValueError('Use up to three short hook lines.')

    stroke, shadow = (26, 23) if cover else (22, 0)
    layers = []
    for index, line in enumerate(lines):
        payoff = cover and index == len(lines) - 1
        f = last if payoff else main
        x, y, right, bottom = f.getbbox(line, stroke_width=stroke)
        ink = Image.new('RGBA', (right - x, bottom - y + shadow))
        pen = ImageDraw.Draw(ink)
        if shadow:
            pen.text((-x, shadow - y), line, font=f, fill='#18151c', stroke_width=stroke)
        pen.text((-x, -y), line, font=f, fill='#ddff49' if payoff else 'white',
                 stroke_width=stroke, stroke_fill='#15141a' if cover else 'black')
        layers.append(ink)
    w, h = max(i.width for i in layers), sum(i.height for i in layers) + (len(layers)-1)*24
    stretch = 1 if cover else 1.022
    scale = min(1, 3500 / (w * stretch), (1510 if cover else 975) / h)
    if scale < .65:
        raise ValueError(f'Split this text into shorter phrases: {text}')
    layer = Image.new('RGBA', (w, h))
    top = 0
    for ink in layers:
        layer.alpha_composite(ink, ((w-ink.width)//2, top))
        top += ink.height + 24
    ratio = width / 4320 * scale
    return layer.resize((round(w * ratio * stretch), round(h * ratio)), Image.Resampling.LANCZOS)


def subtitle_track(path, width, duration, tmp, fonts):
    # Homebrew ffmpeg has no libass. A timed, sparse PNG stream avoids a full
    # image per video frame and keeps SRT text out of ffmpeg's filter language.
    band = (width, round(width * .23))
    blank = Image.new('RGBA', band)
    blank.save(tmp / 'blank.png')
    playlist = ['ffconcat version 1.0']

    def add(name, millis):
        playlist.extend([f'file {name}', 'option framerate 1000', f'duration {millis/1000:.3f}'])

    previous = 0
    for index, (start, end, text) in enumerate(cues(path, duration)):
        if previous < start:
            add('blank.png', start - previous)
        img = lettering(text, width, fonts)
        if img.height > band[1]:
            raise ValueError(f'Split cue {index + 1} into shorter phrases.')
        frame = blank.copy()
        frame.alpha_composite(img, ((width - img.width) // 2, (band[1] - img.height) // 2))
        name = f'{index}.png'
        frame.save(tmp / name)
        add(name, end - start)
        previous = end
    add('blank.png', 1)
    track = tmp / 'captions.ffconcat'
    track.write_text('\n'.join(playlist) + '\n', encoding='ascii')
    return track


def render(video, voice, subtitles, hook, cover_time, out, fonts=FONTS):
    video, out = video.absolute(), out.absolute()
    cover = out.with_suffix('.cover.jpg')
    if out.suffix.lower() != '.mp4':
        raise ValueError('Output must end in .mp4.')
    for target in (out, cover):
        if os.path.lexists(target):
            raise FileExistsError(f'Refusing to overwrite {target}')
    tracks = streams(video)
    if 'video' not in tracks or 'audio' not in tracks:
        raise ValueError('The gameplay master needs both video and game audio.')
    source = tracks['video']
    width, height = source['width'], source['height']
    if any(side.get('rotation', 0) % 180 for side in source.get('side_data_list', [])):
        width, height = height, width
    if width >= height or width % 2 or height % 2:
        raise ValueError('Use a vertical master with even pixel dimensions.')
    duration = float(source.get('duration') or 0)
    if not math.isfinite(duration) or not 0 <= cover_time < duration:
        raise ValueError('Choose a cover timestamp within the video.')
    if voice:
        voice = voice.absolute()
        audio = streams(voice).get('audio')
        if not audio or not 0 < float(audio.get('duration') or 0) <= duration + .001:
            raise ValueError('Narration must have an audio track that fits the master.')

    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as folder:
        tmp = Path(folder)
        track = subtitle_track(subtitles, width, duration, tmp, fonts)
        title = lettering(hook, width, fonts, cover=True)
        title.save(tmp / 'hook.png')
        x, y = (width - title.width) // 2, round(height * .24 - title.height / 2)
        frame = subprocess.check_output(FFMPEG + [
            '-ss', str(cover_time), '-protocol_whitelist', 'file', '-i', str(video),
            '-map', '0:V:0', '-frames:v', '1', '-f', 'image2pipe', '-c:v', 'png', '-'])
        if not frame:
            raise ValueError('No frame at this time. Choose an earlier cover timestamp.')
        picture = Image.open(io.BytesIO(frame)).convert('RGB')
        picture.paste(title, (x, y), title)
        picture.save(tmp / 'cover.jpg', quality=96, subsampling=0)

        command = FFMPEG + ['-protocol_whitelist', 'file', '-i', str(video),
                            '-f', 'concat', '-safe', '0', '-protocol_whitelist', 'file', '-i', str(track),
                            '-i', str(tmp / 'hook.png')]
        # Keep the first-frame hook higher than the profile-grid cover
        # title. Reserve the lower quarter for app controls and the post copy.
        movie_y = round(height * .177 - title.height / 2)
        filters = ('[0:V:0][1:v]overlay=x=0:y=H*0.71-h/2:repeatlast=1[sub];'
                   f"[sub][2:v]overlay=x={x}:y={movie_y}:enable='lt(t,1.7)'[v]")
        audio_label = '0:a:0'
        if voice:
            command += ['-protocol_whitelist', 'file', '-i', str(voice)]
            filters += (';[0:a:0]volume=-18dB[game];[3:a:0]loudnorm=I=-16:TP=-2:LRA=7[voice];'
                        '[game][voice]amix=inputs=2:normalize=0:duration=longest,'
                        'alimiter=limit=0.88:level=0:latency=1[a]')
            audio_label = '[a]'
        command += ['-filter_complex', filters, '-map', '[v]', '-map', audio_label,
                    '-t', str(duration), '-fps_mode', 'passthrough', '-c:v', 'libx264',
                    '-preset', 'medium', '-crf', '16', '-pix_fmt', 'yuv420p',
                    '-c:a', 'aac', '-b:a', '256k', '-ar', '48000', '-movflags', '+faststart',
                    str(tmp / 'cut.mp4')]
        subprocess.run(command, check=True)
        # Hard links publish completed files without clobbering another simultaneous render.
        os.link(tmp / 'cover.jpg', cover)
        try:
            os.link(tmp / 'cut.mp4', out)
        except OSError:
            if cover.samefile(tmp / 'cover.jpg'):
                cover.unlink()
            raise
    return out, cover


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--video', type=Path, required=True)
    parser.add_argument('--voice', type=Path, help='Timed narration. Omit for an already narrated master.')
    parser.add_argument('--subtitles', type=Path, required=True)
    parser.add_argument('--hook', required=True, help='Use | for line breaks, e.g. "ONE MORE|RUN?"')
    parser.add_argument('--cover-time', type=float, default=.4)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--fonts', type=Path, default=FONTS, help='Directory of official TikTok Sans font files')
    try:
        print(*render(**vars(parser.parse_args())), sep='\n')
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f'Render failed: {exc}\n')
