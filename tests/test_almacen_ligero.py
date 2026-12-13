#!/usr/bin/env python3
"""La COPIA LIGERA del repo de datos en el dev (2026-12-13).

    python3 tests/test_almacen_ligero.py

Repos git DE VERDAD, sin framework, como tests/test_almacen_sincronizar.py. El dueño pidió
quitar del dev `foveal-vision-data` («por el momento no lo estoy usando») sin que se pierda
nada, y que de las conversaciones traiga sólo la última. Lo que se fija:

 1. `clonar_ligero` deja en el disco SÓLO lo del coordinador (coordinador/, errores/, el
    índice de conversaciones y la última) y sin historia; los datos de estudios no bajan.
 2. Commitear y empujar desde la copia ligera NO borra en el almacén lo que no se trajo.
    Es el riesgo de verdad: un push que tirase los estudios sería pérdida, no lentitud.
 3. `almacen completar` la convierte en un clon entero.
 4. Lo declarado: el dev ya no clona el repo de GitHub, lo trae con `--ligero`, no repone
    rizo-2, y el almacén acepta filtros (sin eso el dev se bajaría los ~620 MB igual).
"""

import importlib.util
import json
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

ENV = dict(os.environ, GIT_CONFIG_NOSYSTEM="1",
           GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")


def cargar():
    spec = importlib.util.spec_from_file_location("do_droplet", ROOT / "scripts" / "do_droplet.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def git(cwd: Path, *argv: str) -> str:
    p = subprocess.run(["git", "-C", str(cwd), *argv], capture_output=True, text=True, env=ENV)
    if p.returncode != 0:
        raise RuntimeError(f"git {' '.join(argv)} en {cwd}: {p.stderr}")
    return p.stdout.strip()


FICHEROS = {
    "README.md": "datos\n",
    "conversaciones/README.md": "indice\n",
    "conversaciones/2026/09-septiembre/2026-09-15-7bb5c256.jsonl.gz": "vieja\n",
    "conversaciones/2026/12-diciembre/2026-12-06-f5659fe6.jsonl.gz": "penultima\n",
    "conversaciones/2026/12-diciembre/2026-12-13-e29420ed.jsonl.gz": "ultima\n",
    "coordinador/do-1/meta.json": "{}\n",
    "errores/2026-12.md": "un error\n",
    "2026/estudio.bin": "dato de un estudio\n",
    "experimentos-cnn-resultados/pesos.pt": "pesos\n",
}


def almacen(raiz: Path) -> Path:
    """Un almacén de mentira: repo desnudo con la config de verdad y los ficheros de arriba."""
    bare = raiz / "foveal-vision-data.git"
    git(raiz, "init", "-q", "--bare", "-b", "main", str(bare))
    for k, v in CONFIG:
        git(bare, "config", k, v)
    work = raiz / "work"
    git(raiz, "init", "-q", "-b", "main", str(work))
    git(work, "config", "core.autocrlf", "false")
    for rel, txt in FICHEROS.items():
        (work / rel).parent.mkdir(parents=True, exist_ok=True)
        (work / rel).write_text(txt, encoding="utf-8")
    git(work, "add", "-A")
    git(work, "commit", "-q", "-m", "uno")
    (work / "errores/2026-12.md").write_text("un error\notro\n", encoding="utf-8")
    git(work, "commit", "-qam", "dos")
    git(work, "remote", "add", "origin", str(bare))
    git(work, "push", "-q", "origin", "main")
    return bare


def en_disco(clon: Path) -> set[str]:
    return {p.relative_to(clon).as_posix() for p in clon.rglob("*")
            if p.is_file() and ".git" not in p.relative_to(clon).parts}


CONFIG: list = []


def main() -> int:
    mod = cargar()
    CONFIG.extend(mod.CONFIG_ALMACEN)
    fallos = []

    def caso(nombre: str, ok: bool, detalle: str = "") -> None:
        print(("OK   " if ok else "FALLO ") + nombre + (f"  ({detalle})" if detalle and not ok else ""))
        if not ok:
            fallos.append(nombre)

    # --- 0. la última conversación, por nombre --------------------------------
    caso("ultima_conversacion elige la de fecha mayor",
         mod.ultima_conversacion([r for r in FICHEROS if r.startswith("conversaciones/")])
         == "conversaciones/2026/12-diciembre/2026-12-13-e29420ed.jsonl.gz")
    caso("ultima_conversacion sin conversaciones da ''",
         mod.ultima_conversacion(["conversaciones/README.md"]) == "")

    with tempfile.TemporaryDirectory() as t:
        raiz = Path(t)
        bare = almacen(raiz)
        url = bare.as_uri()          # file://: un clon por ruta local ignora --depth y --filter
        src = raiz / "home" / "src"
        src.mkdir(parents=True)
        clon = src / "foveal-vision-data"

        # --- 1. lo que trae ---------------------------------------------------
        ok, detalle = mod.clonar_ligero(url, clon)
        caso("clonar_ligero termina bien", ok, detalle)
        esperado = {"README.md", "conversaciones/README.md",
                    "conversaciones/2026/12-diciembre/2026-12-13-e29420ed.jsonl.gz",
                    "coordinador/do-1/meta.json", "errores/2026-12.md"}
        caso("en el disco SÓLO lo del coordinador y la última conversación",
             en_disco(clon) == esperado, f"{sorted(en_disco(clon) ^ esperado)}")
        caso("sin historia (shallow)", git(clon, "rev-parse", "--is-shallow-repository") == "true")
        caso("origin es el almacén, no GitHub", git(clon, "remote", "get-url", "origin") == url)
        caso("lo no traído se puede leer bajo demanda",
             git(clon, "show", "HEAD:2026/estudio.bin") == "dato de un estudio")

        # --- 2. empujar no borra lo que no se trajo ----------------------------
        nueva = clon / "conversaciones/2026/12-diciembre/2026-12-14-aaaaaaaa.jsonl.gz"
        nueva.write_text("de hoy\n", encoding="utf-8")
        (clon / "coordinador/do-2").mkdir()
        (clon / "coordinador/do-2/meta.json").write_text("{}\n", encoding="utf-8")
        git(clon, "add", "--sparse", "--", "conversaciones", "coordinador")
        git(clon, "commit", "-q", "-m", "archivo automático")
        git(clon, "push", "-q", "origin", "main")
        en_almacen = set(git(bare, "ls-tree", "-r", "--name-only", "main").splitlines())
        perdidos = set(FICHEROS) - en_almacen
        caso("empujar desde la copia ligera NO borra nada del almacén", not perdidos, f"{sorted(perdidos)}")
        caso("...y lo nuevo llega",
             {"conversaciones/2026/12-diciembre/2026-12-14-aaaaaaaa.jsonl.gz",
              "coordinador/do-2/meta.json"} <= en_almacen)

        # --- 3. completar -----------------------------------------------------
        home_real = mod.Path.home
        mod.Path.home = classmethod(lambda cls: raiz / "home")
        try:
            mod.almacen_completar({"repos": ["foveal-vision-data"]}, "")
        finally:
            mod.Path.home = home_real
        caso("completar trae todos los ficheros",
             set(FICHEROS) <= en_disco(clon), f"{sorted(set(FICHEROS) - en_disco(clon))}")
        caso("...y toda la historia", git(clon, "rev-parse", "--is-shallow-repository") == "false"
             and git(clon, "rev-list", "--count", "HEAD") == "3")

    # --- 4. lo declarado --------------------------------------------------------
    dev = json.loads((ROOT / "types" / "dev.json").read_text(encoding="utf-8"))
    post = dev.get("post") or []
    caso("el dev NO clona el repo de datos de GitHub",
         not any("foveal-vision-data" in r for r in dev.get("repos", [])))
    caso("el dev lo trae del almacén con --ligero",
         any("almacen conectar --ligero" in c for c in post))
    caso("el dev NO repone rizo-2 al nacer (se pide: /use revisor -> instalar)",
         not any("web/reponer.sh" in c for c in post))
    config = dict(mod.CONFIG_ALMACEN)
    caso("el almacén acepta filtros y objetos sueltos",
         config.get("uploadpack.allowFilter") == "true"
         and config.get("uploadpack.allowAnySHA1InWant") == "true")

    print(f"\n{'TODO OK' if not fallos else f'{len(fallos)} FALLO(S)'}")
    return 1 if fallos else 0


if __name__ == "__main__":
    raise SystemExit(main())
