#!/usr/bin/env python3
"""
aprobar.py — Aprueba un borrador de la cola y lo publica.

Mueve la nota de cola/ a articulos/, pasa su metadata de cola.json a
articulos.json, marca el tema como publicada en cubiertas.json, quita el
cintillo de borrador y regenera la portada.

Uso:  python3 scripts/aprobar.py <id-del-borrador>
Ej.:  python3 scripts/aprobar.py 2026-07-18-malvinas-sea-lion
"""
import json, os, sys, subprocess, datetime, re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")

def load(n):
    with open(os.path.join(DATA, n), encoding="utf-8") as f: return json.load(f)
def save(n, d):
    with open(os.path.join(DATA, n), "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)

def main(draft_id):
    cola = load("cola.json"); art = load("articulos.json"); cub = load("cubiertas.json")
    draft = next((b for b in cola["borradores"] if b["id"] == draft_id), None)
    if not draft:
        print(f"ERROR: no encontré el borrador '{draft_id}' en la cola."); sys.exit(1)
    # 02/11/2026: numero_label es la etiqueta que el lector ve junto a la cifra
    # ancla. El rastro de verificacion va en numero_fuente, que no se muestra.
    if len(draft.get("numero_label", "")) > 160:
        print(f"ERROR: numero_label de {len(draft['numero_label'])} caracteres (tope 160). "
              "Pasá el rastro de verificación a numero_fuente y dejá una etiqueta corta."); sys.exit(1)

    src = os.path.join(ROOT, "cola", f"{draft_id}.html")
    dst = os.path.join(ROOT, "articulos", f"{draft_id}.html")
    if not os.path.exists(src):
        print(f"ERROR: falta el archivo {src}"); sys.exit(1)

    # 1) mover HTML y limpiar marcas de borrador
    html = open(src, encoding="utf-8").read()
    html = "\n".join(l for l in html.split("\n")
                     if 'class="draft-ribbon"' not in l
                     and 'name="robots" content="noindex"' not in l)
    # quitar el cintillo de borrador del cuerpo (.borrador); la regla CSS queda, es inocua
    html = re.sub(r'\n?<div class="borrador">.*?</div>\s*</div>\s*\n', "\n", html, flags=re.S)
    html = html.replace(
        "Borrador generado por la redacción de agentes y pendiente de aprobación. ",
        "")
    with open(dst, "w", encoding="utf-8") as f: f.write(html)
    os.remove(src)
    # investigacion pedida por un lector: etiqueta destacada arriba del titulo (13/10/2026)
    if draft.get("pedido"):
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import marcar_pedido
        marcar_pedido.marcar(dst)

    # 2) armar entrada de articulos.json
    entry = {
        "id": draft["id"], "titulo": draft["titulo"], "bajada": draft.get("bajada",""),
        "titulo_busqueda": draft.get("titulo_busqueda",""),
        "seccion": draft["seccion"], "formato": draft.get("formato",""),
        "numero": draft.get("numero",""), "numero_label": draft.get("numero_label",""),
        "fecha": draft.get("fecha",""), "hora": draft.get("hora",""),
        "archivo": f"articulos/{draft_id}.html",
        "verificacion": draft.get("verificacion","verificada"),
        "fuentes": draft.get("fuentes",0), "lectura": draft.get("lectura",""),
    }
    # serie en prueba (ej. "plata-deportistas", 11/10/2026): sirve para contar el
    # cupo de la serie y medirla. Solo se copia si el borrador la trae.
    if draft.get("numero_fuente"):
        entry["numero_fuente"] = draft["numero_fuente"]
    if draft.get("serie"):
        entry["serie"] = draft["serie"]
    # turno de una cobertura especial (ej. "brasil-2026-1", 24/10/2026): marca
    # el turno como hecho (agente/local/cobertura_especial.py).
    if draft.get("cobertura"):
        entry["cobertura"] = draft["cobertura"]
    # pedido de lector que contesta la nota (piloto 12/10/2026): cuenta el cupo
    # de una por dia y permite medir las notas pedidas.
    if draft.get("pedido"):
        entry["pedido"] = draft["pedido"]
    # ACTUALIZACION (23/11/2026): un borrador con el MISMO id que una nota ya
    # publicada la reemplaza en su misma URL (Google ya la conoce) y sube a la
    # portada con la fecha nueva. Se guarda la fecha original.
    # Editor, 27/11/2026: una actualizacion NO es noticia nueva. Conserva su fecha y su
    # lugar en la portada (no sube arriba); la fecha del cambio va en "actualizada"
    # (sitemap lastmod, para Google).
    previa = next((a for a in art["articulos"] if a["id"] == draft_id), None)
    if previa:
        entry["publicada_original"] = previa.get("publicada_original") or previa.get("fecha", "")
        entry["actualizaciones"] = previa.get("actualizaciones", 0) + 1
        entry["actualizada"] = entry["fecha"]
        entry["hora_actualizada"] = entry["hora"]
        entry["fecha"] = previa.get("fecha", entry["fecha"])
        entry["hora"] = previa.get("hora", entry["hora"])
        pos = next(i for i, a in enumerate(art["articulos"]) if a["id"] == draft_id)
        art["articulos"][pos] = entry
    else:
        art["articulos"].insert(0, entry)
    art["portal"]["actualizado"] = datetime.datetime.now().astimezone().replace(microsecond=0).isoformat() \
        if os.environ.get("DELTA_NOW") is None else os.environ["DELTA_NOW"]

    # 3) sacar de la cola
    cola["borradores"] = [b for b in cola["borradores"] if b["id"] != draft_id]

    # 4) cubiertas -> publicada
    for t in cub["temas"]:
        if t.get("articulo_id") == draft_id: t["estado"] = "publicada"

    save("articulos.json", art); save("cola.json", cola); save("cubiertas.json", cub)

    # 5) regenerar el sitio, la tarjeta de compartir y los metadatos.
    #    El orden importa: build_portada deja al dia las paginas de seccion, de
    #    donde build_tarjetas saca el color de la nota; e inject_meta se corre
    #    ultimo porque apunta el og:image a la tarjeta, que ya tiene que existir.
    #    build_feed va al final porque cada item cita la tarjeta de su nota.
    for script in ("build_portada.py", "build_tarjetas.py", "inject_meta.py",
                   "build_feed.py"):
        subprocess.run([sys.executable, os.path.join(ROOT, "scripts", script)], check=True)
    # imagen para Instagram (1080x1350, 13/10/2026): si falla, la nota sale igual
    subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "build_ig.py"), draft_id])
    print(f"PUBLICADA: {draft['titulo']}")

    # 6) mostrar el kit social listo para pegar (X + Telegram), si existe
    kit = os.path.join(ROOT, "kits", f"{draft_id}.md")
    if os.path.exists(kit):
        print("\n===== KIT SOCIAL (copiar y pegar) =====\n")
        print(open(kit, encoding="utf-8").read())
        print("\n===== fin del kit =====")
    else:
        print(f"\n[aviso] no hay kit social en kits/{draft_id}.md — "
              "generar el kit para X/Telegram antes de difundir (ver NEWSROOM.md §9).")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Uso: python3 scripts/aprobar.py <id-del-borrador>"); sys.exit(1)
    main(sys.argv[1])
