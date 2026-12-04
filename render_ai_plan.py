import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PLAN = ROOT / "work" / "edit_plan.json"
SOURCE = ROOT.parent / "source.mp4"
OUTPUT_DIR = ROOT.parent / "exports"
OUTPUT_DIR.mkdir(exist_ok=True)
OUTPUT = OUTPUT_DIR / "MIA_AI_PREMIUM.mp4"

if not PLAN.exists():
    raise FileNotFoundError(f"Plan IA introuvable : {PLAN}")
if not SOURCE.exists():
    raise FileNotFoundError(f"Vidéo source introuvable : {SOURCE}")

plan = json.loads(PLAN.read_text(encoding="utf-8"))
scenes = [s for s in plan["scenes"] if s.get("keep")]

if not scenes:
    raise RuntimeError("Aucune scène sélectionnée par l'IA.")

filters = []
labels = []
total_duration = 0

for i, scene in enumerate(scenes):
    start = float(scene["start"])
    end = float(scene["end"])
    if end <= start:
        continue

    duration = end - start
    total_duration += duration
    label = f"v{i}"
    labels.append(f"[{label}]")

    filters.append(
        f"[0:v]trim=start={start}:end={end},"
        f"setpts=PTS-STARTPTS,"
        f"scale=1920:1080:force_original_aspect_ratio=decrease,"
        f"pad=1920:1080:(ow-iw)/2:(oh-ih)/2,"
        f"setsar=1,fps=30,"
        f"eq=contrast=1.04:saturation=1.04,"
        f"unsharp=5:5:0.35:3:3:0.0,"
        f"format=yuv420p[{label}]"
    )

if not labels:
    raise RuntimeError("Les intervalles du plan sont invalides.")

fade_out = max(0, total_duration - 0.8)
filters.append(
    "".join(labels)
    + f"concat=n={len(labels)}:v=1:a=0,"
    + "fade=t=in:st=0:d=0.5,"
    + f"fade=t=out:st={fade_out}:d=0.8,"
    + "format=yuv420p[outv]"
)

command = [
    "ffmpeg", "-y",
    "-i", str(SOURCE),
    "-filter_complex", ";".join(filters),
    "-map", "[outv]",
    "-an",
    "-c:v", "libx264",
    "-preset", "slow",
    "-crf", "17",
    "-movflags", "+faststart",
    str(OUTPUT)
]

print(f"Scènes retenues par Claude : {len(labels)}")
print(f"Durée cible : {total_duration:.1f} secondes")
print("Rendu en cours...")

subprocess.run(command, check=True)

print("\nMONTAGE IA TERMINÉ !")
print("Fichier :", OUTPUT)

