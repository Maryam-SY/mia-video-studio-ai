from pathlib import Path
from uuid import uuid4
import json
import asyncio
import subprocess
from claude_agent_sdk import query, ClaudeAgentOptions

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, FileResponse
from starlette.routing import Route

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = APP_DIR / "uploads"
EXPORT_DIR = ROOT / "exports"

UPLOAD_DIR.mkdir(exist_ok=True)
EXPORT_DIR.mkdir(exist_ok=True)

def probe(path):
    result = subprocess.run([
        "ffprobe", "-v", "quiet", "-print_format", "json",
        "-show_format", "-show_streams", str(path)
    ], capture_output=True, text=True, check=True)
    data = json.loads(result.stdout)
    video = next(s for s in data["streams"] if s["codec_type"] == "video")
    return {
        "duration": round(float(data["format"]["duration"]), 2),
        "width": video["width"],
        "height": video["height"],
        "fps": video.get("r_frame_rate", "unknown"),
        "codec": video.get("codec_name", "unknown"),
        "size_mb": round(int(data["format"].get("size", 0)) / 1048576, 2),
        "has_audio": any(s["codec_type"] == "audio" for s in data["streams"])
    }

async def home(request):
    return HTMLResponse(PAGE)

async def upload(request):
    try:
        form = await request.form()
        file = form.get("video")
        if not file or not file.filename:
            return JSONResponse({"error": "Aucune vidéo sélectionnée."}, status_code=400)
        ext = Path(file.filename).suffix.lower()
        if ext not in {".mp4", ".mov", ".mkv", ".avi", ".webm"}:
            return JSONResponse({"error": "Format vidéo non pris en charge."}, status_code=400)
        name = uuid4().hex + ext
        path = UPLOAD_DIR / name
        path.write_bytes(await file.read())
        info = probe(path)
        return JSONResponse({"filename": name, "info": info, "preview": f"/media/{name}"})
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)

async def media(request):
    name = Path(request.path_params["filename"]).name
    path = UPLOAD_DIR / name
    if not path.is_file():
        return JSONResponse({"error": "Fichier introuvable."}, status_code=404)
    return FileResponse(path)

async def analyze(request):
    try:
        body = await request.json()
        name = Path(body.get("filename", "")).name
        path = UPLOAD_DIR / name
        if not path.is_file():
            return JSONResponse({"error": "Importe une vidéo d'abord."}, status_code=404)
        info = probe(path)
        duration = info["duration"]
        scenes = max(1, round(duration / 5))
        return JSONResponse({
            "info": info,
            "summary": f"Vidéo de {duration} secondes, résolution {info['width']} × {info['height']}.",
            "suggestion": "Montage dynamique : ouverture, séquences principales et conclusion.",
            "estimated_segments": scenes,
            "status": "Analyse technique terminée. Analyse visuelle IA à intégrer."
        })
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)



async def analyze_ai(request):
    try:
        body = await request.json()
        name = Path(body.get("filename", "")).name
        source = UPLOAD_DIR / name

        if not source.is_file():
            return JSONResponse({"error": "Vidéo introuvable."}, status_code=404)

        work = APP_DIR / "work"
        work.mkdir(exist_ok=True)

        contact = work / f"{Path(name).stem}_contact.jpg"
        plan_file = work / f"{Path(name).stem}_edit_plan.json"

        command = [
            "ffmpeg", "-y", "-i", str(source),
            "-vf", "fps=1/3,scale=320:-1,tile=4x5:padding=8:margin=8",
            "-frames:v", "1", str(contact)
        ]
        result = subprocess.run(command, capture_output=True, text=True)

        if result.returncode != 0:
            return JSONResponse({"error": result.stderr[-1500:]}, status_code=500)

        info = probe(source)

        prompt = f"""
Tu es un réalisateur publicitaire et monteur professionnel.
Analyse visuellement cette planche de séquences :
{contact.resolve()}

La vidéo dure {info['duration']} secondes.
Les images sont extraites toutes les 3 secondes, dans l'ordre de lecture.

Crée un plan de montage professionnel.
Retourne UNIQUEMENT un JSON valide selon cette structure :
{{
  "project_style": "style visuel",
  "storytelling": "intention narrative",
  "scenes": [
    {{
      "start": 0,
      "end": 3,
      "visual": "description",
      "keep": true,
      "reason": "raison",
      "pacing": "slow",
      "transition": "cut",
      "color_look": "traitement visuel"
    }}
  ],
  "music_direction": "direction musicale",
  "editing_notes": ["conseil 1", "conseil 2"]
}}

Les temps sont en secondes. Ne dépasse pas la durée réelle.
Évite les scènes redondantes et privilégie les meilleurs plans.
Ne prétends pas voir des détails absents des images.
"""

        options = ClaudeAgentOptions(
            allowed_tools=["Read"],
            max_turns=2,
            max_budget_usd=1.50,
            cwd=str(ROOT)
        )

        collected = []

        async for message in query(prompt=prompt, options=options):
            if hasattr(message, "content"):
                for block in message.content:
                    if hasattr(block, "text"):
                        collected.append(block.text)

        response = "\n".join(collected).strip()
        start = response.find("{")
        end = response.rfind("}")

        if start < 0 or end < start:
            raise RuntimeError("Claude n'a pas retourné de plan JSON.")

        plan = json.loads(response[start:end + 1])
        plan_file.write_text(
            json.dumps(plan, ensure_ascii=False, indent=2),
            encoding="utf-8"
        )

        kept = [s for s in plan.get("scenes", []) if s.get("keep")]

        return JSONResponse({
            "status": "Analyse visuelle Claude terminée",
            "style": plan.get("project_style", ""),
            "storytelling": plan.get("storytelling", ""),
            "kept_scenes": len(kept),
            "total_scenes": len(plan.get("scenes", [])),
            "plan": plan
        })

    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


async def render_ai(request):
    try:
        body = await request.json()
        name = Path(body.get("filename", "")).name
        source = UPLOAD_DIR / name

        if not source.is_file():
            return JSONResponse({"error": "Vidéo introuvable."}, status_code=404)

        plan_file = APP_DIR / "work" / f"{Path(name).stem}_edit_plan.json"

        if not plan_file.is_file():
            return JSONResponse(
                {"error": "Lance d'abord l'analyse Claude."},
                status_code=400
            )

        plan = json.loads(plan_file.read_text(encoding="utf-8"))
        scenes = [
            s for s in plan.get("scenes", [])
            if s.get("keep") and float(s["end"]) > float(s["start"])
        ]

        if not scenes:
            return JSONResponse({"error": "Aucune scène retenue."}, status_code=400)

        aspect = body.get("aspect", "16:9")
        width, height = (720, 1280) if aspect == "9:16" else (1920, 1080)

        info = probe(source)
        duration = info["duration"]
        has_audio = info["has_audio"]

        filters = []
        video_inputs = []
        audio_inputs = []
        total = 0

        for i, scene in enumerate(scenes):
            start = max(0, float(scene["start"]))
            end = min(duration, float(scene["end"]))

            if end <= start:
                continue

            total += end - start
            filters.append(
                f"[0:v]trim=start={start}:end={end},"
                f"setpts=PTS-STARTPTS,"
                f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
                f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,"
                f"setsar=1,fps=30,"
                f"eq=contrast=1.03:saturation=1.04,"
                f"unsharp=5:5:0.3:3:3:0,"
                f"format=yuv420p[v{i}]"
            )
            video_inputs.append(f"[v{i}]")

            if has_audio:
                filters.append(
                    f"[0:a]atrim=start={start}:end={end},"
                    f"asetpts=PTS-STARTPTS,"
                    f"aresample=48000,"
                    f"aformat=sample_fmts=fltp:channel_layouts=stereo[a{i}]"
                )
                audio_inputs.append(f"[a{i}]")

        if not video_inputs:
            return JSONResponse({"error": "Aucune séquence valide."}, status_code=400)

        count = len(video_inputs)
        audio_count = 1 if has_audio else 0

        concat = "".join(video_inputs + audio_inputs)
        concat += f"concat=n={count}:v=1:a={audio_count}[vcat]"
        if has_audio:
            concat += "[acat]"
        filters.append(concat)

        fade_start = max(0, total - 0.7)
        filters.append(
            f"[vcat]fade=t=in:st=0:d=0.5,"
            f"fade=t=out:st={fade_start}:d=0.7[vout]"
        )

        if has_audio:
            filters.append(
                f"[acat]afade=t=in:st=0:d=0.3,"
                f"afade=t=out:st={fade_start}:d=0.7[aout]"
            )

        output_name = f"MIA_AI_{uuid4().hex[:8]}.mp4"
        output = EXPORT_DIR / output_name

        command = [
            "ffmpeg", "-y", "-i", str(source),
            "-filter_complex", ";".join(filters),
            "-map", "[vout]"
        ]

        if has_audio:
            command += ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]
        else:
            command += ["-an"]

        command += [
            "-c:v", "libx264", "-preset", "medium",
            "-crf", "18", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", str(output)
        ]

        result = subprocess.run(command, capture_output=True, text=True)

        if result.returncode != 0:
            return JSONResponse({"error": result.stderr[-2500:]}, status_code=500)

        return JSONResponse({
            "status": "Montage IA terminé",
            "filename": output_name,
            "url": f"/download/{output_name}",
            "duration": round(total, 2),
            "scenes": count,
            "aspect": aspect
        })

    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


async def export_video(request):
    try:
        body = await request.json()
        name = Path(body.get("filename", "")).name
        source = UPLOAD_DIR / name
        if not source.is_file():
            return JSONResponse({"error": "Vidéo source introuvable."}, status_code=404)

        aspect = body.get("aspect", "16:9")
        if aspect == "9:16":
            width, height = 720, 1280
        else:
            width, height = 1280, 720

        info = probe(source)
        duration = info["duration"]
        fade_start = max(0, duration - 0.8)
        vf = (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,"
            "eq=contrast=1.06:saturation=1.08,"
            f"fade=t=in:st=0:d=0.5,"
            f"fade=t=out:st={fade_start}:d=0.8"
        )

        output_name = f"MIA_{uuid4().hex[:8]}.mp4"
        output = EXPORT_DIR / output_name
        command = [
            "ffmpeg", "-y", "-i", str(source),
            "-vf", vf, "-c:v", "libx264", "-preset", "ultrafast",
            "-crf", "20", "-pix_fmt", "yuv420p",
            "-map", "0:a?", "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart", str(output)
        ]
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode != 0:
            return JSONResponse({"error": result.stderr[-1800:]}, status_code=500)

        return JSONResponse({
            "status": "Export terminé",
            "filename": output_name,
            "url": f"/download/{output_name}"
        })
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)

async def download(request):
    name = Path(request.path_params["filename"]).name
    path = EXPORT_DIR / name
    if not path.is_file():
        return JSONResponse({"error": "Export introuvable."}, status_code=404)
    return FileResponse(path, filename=name)

PAGE = r"""
<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>MIA Video Studio AI</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#090d16;color:#eef3ff;font-family:Segoe UI,Arial}
header{height:76px;border-bottom:1px solid #202b3d;display:flex;align-items:center;justify-content:space-between;padding:0 5%}
.logo{font-size:21px;font-weight:800;letter-spacing:1px}.logo span{color:#36aaff}
.tag{color:#8fa3bd;font-size:12px;letter-spacing:2px}
main{max-width:1100px;margin:45px auto;padding:0 22px}
h1{font-size:38px;margin-bottom:8px}h1 span{color:#39aaff}
.sub{color:#8fa3bd;margin-bottom:32px}
.layout{display:grid;grid-template-columns:1.35fr 1fr;gap:22px}
.panel{background:#111a29;border:1px solid #26364d;border-radius:16px;padding:24px}
h2{font-size:17px;margin:0 0 20px}
.drop{border:1px dashed #45617e;border-radius:12px;padding:35px 15px;text-align:center;background:#0c1421}
input,select,button{font:inherit}input[type=file]{max-width:100%;margin-top:15px;color:#9db2cb}
video{width:100%;max-height:300px;background:#05080d;border-radius:10px;margin-top:18px}
button{border:0;border-radius:9px;padding:13px 18px;background:#1689e8;color:white;font-weight:700;cursor:pointer;margin:8px 5px 0 0}
button.secondary{background:#263b55}button:disabled{opacity:.4;cursor:not-allowed}
select{background:#0b1422;color:white;border:1px solid #344b65;border-radius:8px;padding:12px;width:100%;margin:8px 0}
.stat{padding:13px;background:#0b1422;border-radius:9px;margin:8px 0;color:#b8c9df;font-size:14px}
#status{white-space:pre-wrap;color:#65bdff;margin-top:15px;font-size:13px}
#result a{color:#55baff;font-weight:bold}
footer{color:#63758d;text-align:center;margin:40px 0;font-size:12px}
@media(max-width:750px){.layout{grid-template-columns:1fr}h1{font-size:29px}}
</style>
</head>
<body>
<header><div class="logo">MIA <span>VIDEO STUDIO</span></div><div class="tag">CREATIVE AI WORKSPACE</div></header>
<main>
<h1>Transforme tes vidéos avec <span>MIA AI.</span></h1>
<div class="sub">Importe · Analyse · Monte · Exporte</div>
<div class="layout">
<section class="panel">
<h2>01 / Import vidéo</h2>
<div class="drop">
<div>Choisis une vidéo à monter</div>
<input id="file" type="file" accept="video/*">
</div>
<video id="preview" controls hidden></video>
<div id="details"></div>
<button id="analyze" class="secondary" disabled>Analyser la vidéo</button>
<button id="analyzeAI" disabled>Analyser avec Claude AI</button>
<button id="renderAI" disabled>Générer le montage IA</button>
</section>
<section class="panel">
<h2>02 / Studio de montage</h2>
<label for="aspect">Format d'export</label>
<select id="aspect"><option value="16:9">Horizontal · 16:9</option><option value="9:16">Vertical · 9:16</option></select>
<div class="stat">Moteur vidéo : FFmpeg 9.1</div>
<div class="stat">Analyse : informations techniques + préparation du montage</div>
<div class="stat">Export : H.264 · MP4 · qualité élevée</div>
<button id="export" disabled>Générer mon montage</button>
<div id="status">En attente de ta vidéo.</div>
<div id="result"></div>
</section>
</div>
</main>
<footer>MIA DIGITAL GROUP · MIA VIDEO STUDIO AI · VERSION 0.1</footer>
<script>
let filename=null;
const statusBox=document.getElementById('status');
const fileInput=document.getElementById('file');
const analyzeBtn=document.getElementById('analyze');
const exportBtn=document.getElementById('export');
fileInput.addEventListener('change',async()=>{
 const file=fileInput.files[0]; if(!file)return;
 statusBox.textContent="Import en cours...";
 analyzeBtn.disabled=true;exportBtn.disabled=true;
 const data=new FormData();data.append('video',file);
 try{
  const r=await fetch('/api/upload',{method:'POST',body:data});
  const j=await r.json();if(!r.ok)throw Error(j.error);
  filename=j.filename;
  const v=document.getElementById('preview');v.src=j.preview;v.hidden=false;
  const i=j.info;
  document.getElementById('details').innerHTML=
   `<div class="stat">${i.width} × ${i.height} · ${i.duration}s · ${i.size_mb} MB</div>`;
  analyzeBtn.disabled=false;exportBtn.disabled=false;document.getElementById('analyzeAI').disabled=false;document.getElementById('renderAI').disabled=true;
  statusBox.textContent="Vidéo importée. Tu peux lancer l'analyse.";
 }catch(e){statusBox.textContent="Erreur : "+e.message}
});
analyzeBtn.addEventListener('click',async()=>{
 statusBox.textContent="Analyse technique...";
 try{
  const r=await fetch('/api/analyze',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({filename})});
  const j=await r.json();if(!r.ok)throw Error(j.error);
  statusBox.textContent=j.summary+"\n"+j.suggestion+"\n"+j.status+"\nSegments indicatifs : "+j.estimated_segments;
 }catch(e){statusBox.textContent="Erreur : "+e.message}
});

document.getElementById('analyzeAI').addEventListener('click',async()=>{
 const b=document.getElementById('analyzeAI');
 b.disabled=true;
 statusBox.textContent="Claude analyse les images de ta vidéo...";
 try{
  const r=await fetch('/api/analyze-ai',{
   method:'POST',
   headers:{'Content-Type':'application/json'},
   body:JSON.stringify({filename})
  });
  const j=await r.json();
  if(!r.ok)throw Error(j.error);
  statusBox.textContent=
   j.status+"\nStyle : "+j.style+
   "\nScènes retenues : "+j.kept_scenes+"/"+j.total_scenes+
   "\n\n"+j.storytelling;
  document.getElementById('renderAI').disabled=false;
 }catch(e){
  statusBox.textContent="Erreur IA : "+e.message;
 }finally{
  b.disabled=false;
 }
});

document.getElementById('renderAI').addEventListener('click',async()=>{
 const b=document.getElementById('renderAI');
 b.disabled=true;
 statusBox.textContent="MIA exécute le plan de montage de Claude...";
 document.getElementById('result').innerHTML="";
 try{
  const r=await fetch('/api/render-ai',{
   method:'POST',
   headers:{'Content-Type':'application/json'},
   body:JSON.stringify({
    filename,
    aspect:document.getElementById('aspect').value
   })
  });
  const j=await r.json();
  if(!r.ok)throw Error(j.error);
  statusBox.textContent=j.status+
   "\nDurée : "+j.duration+" secondes"+
   "\nScènes : "+j.scenes;
  document.getElementById('result').innerHTML=
   `<p><a href="${j.url}" download>Télécharger ${j.filename}</a></p>`;
 }catch(e){
  statusBox.textContent="Erreur montage IA : "+e.message;
 }finally{
  b.disabled=false;
 }
});


exportBtn.addEventListener('click',async()=>{
 exportBtn.disabled=true;statusBox.textContent="Montage en cours... Patiente pendant l'export.";
 document.getElementById('result').innerHTML="";
 try{
  const r=await fetch('/api/export',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({filename,aspect:document.getElementById('aspect').value})});
  const j=await r.json();if(!r.ok)throw Error(j.error);
  statusBox.textContent=j.status;
  document.getElementById('result').innerHTML=`<p><a href="${j.url}" download>Télécharger ${j.filename}</a></p>`;
 }catch(e){statusBox.textContent="Erreur : "+e.message}
 finally{exportBtn.disabled=false}
});
</script>
</body>
</html>
"""

routes = [
    Route("/", home),
    Route("/api/upload", upload, methods=["POST"]),
    Route("/api/analyze", analyze, methods=["POST"]),
    Route("/api/analyze-ai", analyze_ai, methods=["POST"]),
    Route("/api/render-ai", render_ai, methods=["POST"]),
    Route("/api/export", export_video, methods=["POST"]),
    Route("/media/{filename}", media),
    Route("/download/{filename}", download)
]

app = Starlette(debug=False, routes=routes)
