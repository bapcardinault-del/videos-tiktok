#!/usr/bin/env python3
"""Longue vidéo -> clips verticaux 1080x1920 sous-titrés.

  clip.py transcribe video.mp4 words.json        (ElevenLabs Scribe)
  clip.py render video.mp4 words.json clips.json sortie/

words.json : [{"text": "Bonjour", "start": 0.0, "end": 0.4}, ...]
clips.json : [{"name": "01", "start": 12.0, "end": 48.5, "hook": "Titre",
               "layout": "crop" | "blur", "x": 0.5}]
  crop = plein écran, x = position horizontale du cadrage (0 gauche, 1 droite)
  blur = image entière sur fond flouté
"""
import json
import os
import subprocess
import sys
import tempfile

HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Sub,Inter,84,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,7,2,2,120,120,560,1
Style: Hook,Inter,64,&H00000000,&H00000000,&H00FFFFFF,&H00FFFFFF,-1,0,0,0,100,100,0,0,3,18,0,8,120,120,260,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def ts(t):
    cs = max(0, round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02}:{cs // 100 % 60:02}.{cs % 100:02}"


def esc(s):
    return s.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ").strip()


def groups(words):
    """Regroupe par 3 mots, coupe aux silences et à la ponctuation forte."""
    out, cur = [], []
    for w in words:
        if cur and (len(cur) == 3 or w["start"] - cur[-1]["end"] > 0.6 or cur[-1]["text"][-1] in ".?!"):
            out.append(cur)
            cur = []
        cur.append(w)
    return out + [cur] if cur else out


def subtitles(words, clip):
    a, b = clip["start"], clip["end"]
    inside = [w for w in words if esc(w["text"]) and w["end"] > a and w["start"] < b]
    lines = []
    if clip.get("hook"):
        lines.append(f"Dialogue: 1,{ts(0)},{ts(min(4, b - a))},Hook,,0,0,0,,{esc(clip['hook'])}")
    for g in groups(inside):
        for i, w in enumerate(g):  # mot prononcé en jaune
            end = g[i + 1]["start"] if i + 1 < len(g) else w["end"]
            text = " ".join(
                (r"{\c&H00E5FF&}" + esc(x["text"]) + r"{\c&HFFFFFF&}") if x is w else esc(x["text"]) for x in g)
            lines.append(f"Dialogue: 0,{ts(max(w['start'], a) - a)},{ts(min(end, b) - a)},Sub,,0,0,0,,{text}")
    return HEADER + "\n".join(lines) + "\n"


def render(video, words, clip, outdir):
    out = os.path.abspath(os.path.join(outdir, f"{clip['name']}.mp4"))
    if clip.get("layout", "crop") == "blur":
        vf = ("[0:v]split[a][b];[a]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
              "boxblur=30:2[bg];[b]scale=1080:1920:force_original_aspect_ratio=decrease[fg];"
              "[bg][fg]overlay=(W-w)/2:(H-h)/2")
    else:
        vf = ("[0:v]scale=1080:1920:force_original_aspect_ratio=increase,"
              f"crop=1080:1920:(iw-1080)*{float(clip.get('x', 0.5))}:(ih-1920)/2")
    with tempfile.TemporaryDirectory() as tmp:
        with open(os.path.join(tmp, "s.ass"), "w", encoding="utf-8") as f:
            f.write(subtitles(words, clip))
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-ss", str(clip["start"]), "-t", str(clip["end"] - clip["start"]),
             "-i", os.path.abspath(video), "-filter_complex", vf + ",setsar=1,ass=s.ass[v]",
             "-map", "[v]", "-map", "0:a?", "-af", "loudnorm=I=-14:TP=-1.5", "-ar", "48000",
             "-c:v", "libx264", "-crf", "20", "-preset", "medium", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out], check=True, cwd=tmp)
    print(out)


def transcribe(video, dest):
    with tempfile.TemporaryDirectory() as tmp:
        audio = os.path.join(tmp, "a.mp3")
        subprocess.run(["ffmpeg", "-v", "error", "-i", video, "-vn", "-ac", "1", "-b:a", "64k", audio], check=True)
        key = os.environ.get("ELEVENLABS_API_KEY", "dummy")  # en session cloud, le proxy met la vraie clé
        r = subprocess.run(
            ["curl", "-sS", "https://api.elevenlabs.io/v1/speech-to-text", "-H", f"xi-api-key: {key}",
             "--form-string", "model_id=scribe_v1", "-F", f"file=@{audio}"], check=True, capture_output=True, text=True)
    data = json.loads(r.stdout)
    if "words" not in data:
        sys.exit(f"Transcription refusée : {r.stdout[:300]}")
    words = [{k: w[k] for k in ("text", "start", "end")} for w in data["words"] if w["type"] == "word"]
    with open(dest, "w", encoding="utf-8") as f:
        json.dump(words, f, ensure_ascii=False)
    print(f"{len(words)} mots -> {dest}")


if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) == 3 and args[0] == "transcribe":
        transcribe(*args[1:])
    elif len(args) == 5 and args[0] == "render":
        os.makedirs(args[4], exist_ok=True)
        with open(args[2], encoding="utf-8") as f:
            all_words = json.load(f)
        with open(args[3], encoding="utf-8") as f:
            for c in json.load(f):
                render(args[1], all_words, c, args[4])
    else:
        sys.exit(__doc__)
