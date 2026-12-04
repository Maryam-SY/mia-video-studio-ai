import asyncio
import json
import os
from pathlib import Path
from claude_agent_sdk import query, ClaudeAgentOptions

BASE = Path(__file__).resolve().parent
IMAGE = (BASE / "work" / "contact_sheet.jpg").resolve()
OUTPUT = BASE / "work" / "edit_plan.json"

async def main():
    if not IMAGE.exists():
        raise FileNotFoundError(f"Image introuvable : {IMAGE}")

    prompt = f"""
Tu es un réalisateur et monteur vidéo publicitaire senior.
Observe attentivement cette planche de séquences vidéo :
{IMAGE}

Construis un plan de montage professionnel pour une publicité premium.
La vidéo source dure environ 34,5 secondes. Les images sont extraites
à intervalles de 2 secondes.

Retourne UNIQUEMENT un JSON valide, sans markdown, avec cette structure :
{{
  "project_style": "description du style",
  "storytelling": "intention narrative",
  "scenes": [
    {{
      "start": 0,
      "end": 4,
      "visual": "description de la scène",
      "keep": true,
      "reason": "raison du choix",
      "pacing": "slow|medium|fast",
      "transition": "cut|fade|dissolve",
      "color_look": "description du traitement"
    }}
  ],
  "titles": [
    {{"time": 1, "duration": 3, "text": "TEXTE", "position": "center"}}
  ],
  "music_direction": "direction musicale",
  "editing_notes": ["consigne 1", "consigne 2"]
}}

Ne prétends pas voir des détails absents des images.
Privilégie les meilleurs plans, la cohérence et un rendu cinématographique.
Les temps doivent être exprimés en secondes.
"""

    options = ClaudeAgentOptions(
        allowed_tools=["Read"],
        max_turns=2,
        max_budget_usd=1.50,
        cwd=str(BASE.parent)
    )

    collected = []
    async for message in query(prompt=prompt, options=options):
        if hasattr(message, "content"):
            for block in message.content:
                if hasattr(block, "text"):
                    collected.append(block.text)
        if hasattr(message, "total_cost_usd"):
            print("Coût communiqué par le SDK :", message.total_cost_usd)

    response = "\n".join(collected).strip()
    start = response.find("{")
    end = response.rfind("}")
    if start < 0 or end < start:
        raise RuntimeError("Claude n'a pas retourné de JSON exploitable.")

    plan = json.loads(response[start:end + 1])
    OUTPUT.write_text(
        json.dumps(plan, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

    print("\nPLAN DE MONTAGE IA CRÉÉ :", OUTPUT)
    print(json.dumps(plan, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    asyncio.run(main())
