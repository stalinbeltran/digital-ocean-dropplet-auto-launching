#!/usr/bin/env python3
"""`pulso` y la proteccion de `destroy` con trabajo en curso (D1, 2026-12-13).

    python3 tests/test_pulso_y_destroy.py

Sin framework y sin dependencias, como el resto de este repo.

QUE SE FIJA AQUI, por orden de lo que cuesta si se rompe (R10):

  1. Que el FRENO no se pueda bloquear: `destroy --tag` (apagar-do) destruye aunque
     haya trabajo en curso. Un freno que se bloquea deja facturas vivas (R11).
  2. Que no saber NO bloquee: si la maquina no contesta, se avisa y se destruye.
  3. Lo que pidio el dueno: con claude a mitad de un turno, el primer `destroy --yes`
     NO destruye, y repetirlo en 10 min SI. Y una marca caducada no confirma nada.
  4. Que un dev que se destruye a si mismo desde su chat no se vea «ocupado» por el
     propio turno que lo pide.
  5. Que `pulso`/`ocupado` sean DATO del servicio y no se repitan por compartir repo.
"""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def cargar():
    spec = importlib.util.spec_from_file_location("do_droplet", ROOT / "scripts" / "do_droplet.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Args:
    def __init__(self, name="dev", tag=None, yes=True):
        self.name, self.tag, self.yes = name, tag, yes


def main() -> int:
    mod = cargar()
    mod.force_utf8_output()   # lo hace main(); aqui se llama a cmd_destroy directamente
    fallos = 0

    def caso(nombre: str, ok: bool, detalle: str = "") -> None:
        nonlocal fallos
        fallos += not ok
        print(f"  {'ok   ' if ok else 'FALLO'} {nombre}{'  -> ' + detalle if detalle else ''}")

    # --- los descriptores ---------------------------------------------------
    coord = mod.load_service("telegram-coordinator")
    caso("telegram-coordinator declara pulso y ocupado",
         coord["pulso"] == "node scripts/pulso.mjs" and coord["ocupado"] == "node scripts/pulso.mjs --ocupado")
    caso("su pre_destroy archiva la conversación a medias Y sube el journal",
         "guardar-conversacion.mjs" in coord["pre_destroy"] and "--con-journal" in coord["pre_destroy"],
         coord["pre_destroy"])
    caso("un servicio que no lo declara queda con '' (no rompe nada)",
         mod.load_service("graph-simulator")["ocupado"] == "")
    cmds = mod.comandos_de_servicio("ocupado")
    coordinador = [c for c in cmds if c[1] == "telegram-coordinator"]
    caso("dev y mini comparten coordinador: el comando sale UNA vez, con los dos nombres",
         len(coordinador) == 1 and sorted(coordinador[0][0]) == ["telegram-coordinator", "telegram-launcher"],
         str(coordinador))

    s = mod.script_de_servicio("telegram-coordinator", "node scripts/pulso.mjs --ocupado",
                               {"COORD_SESSION": "-100_main"})
    caso("el script sale con NO_INSTALADO si el repo no está", f"exit {mod.NO_INSTALADO}" in s)
    caso("y corre como el dueño del repo, con shell de login", 'exec sudo -u "$U" -H bash -lc' in s)
    caso("el entorno va DENTRO del comando, entrecomillado",
         "COORD_SESSION=" in s and "-100_main" in s and s.index("COORD_SESSION=") < s.index("node scripts/pulso.mjs"), s)

    # --- destroy, con todo lo de fuera simulado ------------------------------
    dev = {"id": 4242, "name": "dev", "networks": {"v4": [{"type": "public", "ip_address": "10.0.0.9"}]}}
    estado = {"ocupado": (["Tema principal: turno de «c» en curso desde 20:05:11 UTC (1 h 40 min)"], ""),
              "borrados": [], "limpiados": [], "orden": []}

    mod.find_droplets = lambda name="", tag="": [dev]
    mod.ocupaciones_de = lambda d, timeout=30: (estado["orden"].append("pregunta"), estado["ocupado"])[1]
    mod.limpiar_antes_de_destruir = lambda d: (estado["orden"].append("recoge"), estado["limpiados"].append(d["id"]))
    mod.api = lambda metodo, ruta, *a, **k: (estado["orden"].append("borra"), estado["borrados"].append(ruta))
    mod.wait_until_gone = lambda ids, timeout=120: None
    mod.confirmar = lambda pregunta: True

    tmp = Path(tempfile.mkdtemp())
    os.environ["DO_DESTROY_PENDIENTES"] = str(tmp / "pendientes.json")

    def destroy(args):
        estado["borrados"].clear()
        estado["orden"].clear()
        try:
            mod.cmd_destroy(args)
            return 0
        except SystemExit as e:
            return e.code

    code = destroy(Args())
    caso("1er destroy --yes con claude trabajando: NO borra", estado["borrados"] == [], str(estado["borrados"]))
    caso("  y sale con error (el bot publica el porqué)", code == 1, str(code))
    caso("  y apunta la confirmación por id", "4242" in mod.confirmaciones_vivas())
    caso("  y no corre la recogida (la máquina sigue viva)", estado["orden"] == ["pregunta"], str(estado["orden"]))

    code = destroy(Args())
    caso("2º destroy --yes dentro de 10 min: SÍ borra", estado["borrados"] == ["/v2/droplets/4242"], str(estado["borrados"]))
    caso("  pregunta ANTES de recoger y de borrar", estado["orden"] == ["pregunta", "recoge", "borra"], str(estado["orden"]))
    caso("  y la confirmación se gasta", "4242" not in mod.confirmaciones_vivas())

    (tmp / "pendientes.json").write_text(json.dumps({"4242": time.time() - mod.CONFIRMAR_DESTROY_S - 5}))
    destroy(Args())
    caso("una marca CADUCADA no confirma nada", estado["borrados"] == [], str(estado["borrados"]))
    (tmp / "pendientes.json").unlink()

    destroy(Args(name=None, tag="ephemeral"))
    caso("destroy --tag (el FRENO) borra aunque haya trabajo en curso",
         estado["borrados"] == ["/v2/droplets/4242"], str(estado["borrados"]))

    estado["ocupado"] = ([], "  dev: no contesta por SSH; no sé si tiene trabajo en curso.")
    destroy(Args())
    caso("si NO se puede saber, se avisa y se borra (no saber no es saber que va mal)",
         estado["borrados"] == ["/v2/droplets/4242"], str(estado["borrados"]))

    estado["ocupado"] = ([], "")
    destroy(Args())
    caso("libre: borra a la primera", estado["borrados"] == ["/v2/droplets/4242"])

    estado["ocupado"] = (["turno en curso"], "")
    mod.confirmar = lambda pregunta: True
    destroy(Args(yes=False))
    caso("sin --yes (terminal): se enseña y la pregunta ES la confirmación",
         estado["borrados"] == ["/v2/droplets/4242"], str(estado["borrados"]))

    # --- ocupaciones_de, con el ssh simulado ---------------------------------
    mod2 = cargar()
    mod2.wait_for_ssh = lambda ip, timeout=300: 22
    llamadas = []

    def remoto(codigo, salida="", err=""):
        def f(ip, port, script, timeout=None):
            llamadas.append(script)
            if isinstance(codigo, Exception):
                raise codigo
            return codigo, salida, err
        return f

    mod2.run_remote_split = remoto(10, "Tema principal: turno de «c» en curso\n")
    lineas, aviso = mod2.ocupaciones_de(dev)
    caso("exit 10 = ocupado, con sus líneas", lineas == ["Tema principal: turno de «c» en curso"] and not aviso,
         f"{lineas} {aviso!r}")

    mod2.run_remote_split = remoto(mod2.NO_INSTALADO)
    caso("NO_INSTALADO = libre, sin aviso", mod2.ocupaciones_de(dev) == ([], ""))

    mod2.run_remote_split = remoto(subprocess.TimeoutExpired("ssh", 30))
    lineas, aviso = mod2.ocupaciones_de(dev)
    caso("si el ssh se cuelga: no bloquea, avisa", lineas == [] and "no pude preguntar" in aviso, aviso)

    mod2.run_remote_split = remoto(2, "", "no lo sé: ni latido ni /proc")
    lineas, aviso = mod2.ocupaciones_de(dev)
    caso("un código raro = no sé, con la pista", lineas == [] and "ni latido ni /proc" in aviso, aviso)

    llamadas.clear()
    mod2.run_remote_split = remoto(0)
    os.environ["COORD_SESSION"] = "-100_main"
    mod2.mi_droplet_id = lambda: 4242
    mod2.ocupaciones_de(dev)
    caso("destroy desde un turno del bot de ESA máquina: se le dice qué turno no contar",
         any("COORD_SESSION=" in s and "-100_main" in s for s in llamadas))
    llamadas.clear()
    mod2.mi_droplet_id = lambda: 999
    mod2.ocupaciones_de(dev)
    caso("desde OTRA máquina no se pasa (allí ese turno no existe)",
         llamadas and not any("COORD_SESSION" in s for s in llamadas))
    del os.environ["COORD_SESSION"]

    print(f"\n{'TODO OK' if not fallos else f'{fallos} FALLO(S)'}")
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
